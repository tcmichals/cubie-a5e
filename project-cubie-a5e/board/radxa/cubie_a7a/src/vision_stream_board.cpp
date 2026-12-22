// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * vision_stream_board.cpp - C++20 Boost.Asio Coroutine & Zero-Copy V4L2/Cedrus/NPU Streamer
 *
 * Replaces multi-threaded blocking V4L2/socket loops and per-frame malloc/memcpy
 * with:
 *   1. Single-threaded Boost.Asio epoll reactor (`io_context{1}` on A55 CPU 1)
 *      using C++20 stackless coroutines (`asio::awaitable`) for V4L2 capture, Cedrus
 *      H.264/H.265 M2M encode, non-blocking scatter-gather TCP (`async_write`), ISP
 *      control RX (`async_read`), and 1 Hz telemetry (`steady_timer`). Blocking ISP,
 *      sensor and VCM ioctls run on a separate thread (`IspWorker`).
 *   2. Message-level TCP write synchronization via `asio::experimental::concurrent_channel`
 *      holding zero-copy V4L2/CMA buffer references (zero heap allocations or payload
 *      memcpy in steady state, with non-IDR P-frame shedding on Wi-Fi congestion).
 *   3. Dedicated NPU worker OS thread pinned to Cortex-A55 (`CPU 2` by default,
 *      keeping BOTH Cortex-A76 cores `CPU 6` and `CPU 7` free for flight control /
 *      autonomy, with `CPU 7` strictly blocked as `isolcpus=7`), running LUT+NEON
 *      NV12->RGB300 directly into `TfLiteTensorData(input)`.
 *
 * Host verification build:
 *   g++ -std=c++20 -Wall -Wextra -Werror -O2 -pthread -DVISION_HOST_TEST \
 *       vision_stream_board.cpp -o vision_stream_board
 */

#ifndef VISION_HOST_TEST
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#endif

#if defined(__GNUC__) && !defined(__clang__)
/* Boost 1.83 awaitable_frame_base::operator new inlines std::aligned_alloc (GCC PR114328) */
#pragma GCC diagnostic ignored "-Wmismatched-new-delete"
#endif

#include <boost/asio.hpp>
#include <boost/asio/as_tuple.hpp>
#include <boost/asio/experimental/concurrent_channel.hpp>

#include <algorithm>
#include <array>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <condition_variable>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <thread>
#include <unistd.h>
#include <vector>

#if defined(__aarch64__)
#include <arm_neon.h>
#endif

#ifndef VISION_HOST_TEST
#include <dlfcn.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <linux/i2c-dev.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <sched.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#ifndef V4L2_PIX_FMT_HEVC
#define V4L2_PIX_FMT_HEVC v4l2_fourcc('H', 'E', 'V', 'C')
#endif
#ifndef V4L2_BUF_TYPE_META_OUTPUT
#define V4L2_BUF_TYPE_META_OUTPUT 14
#endif
#endif

namespace asio = boost::asio;
using asio::ip::tcp;
using boost::system::error_code;

namespace {

constexpr uint8_t CUBV_MAGIC0 = 'C';
constexpr uint8_t CUBV_MAGIC1 = 'U';
constexpr uint8_t CUBV_MAGIC2 = 'B';
constexpr uint8_t CUBV_MAGIC3 = 'V';
constexpr uint8_t CUBV_VERSION = 1u;
constexpr uint32_t CUBV_MAX_PAYLOAD = 16u * 1024u * 1024u;
constexpr uint8_t CUBV_GLOBAL_CAM = 0xFFu;
constexpr int FLIGHT_ISOLATED_CPU = 7;

enum cubv_msg_type : uint8_t {
	CUBV_MSG_HELLO = 1,
	CUBV_MSG_VIDEO_FRAME = 2,
	CUBV_MSG_DETECTIONS = 3,
	CUBV_MSG_STATS = 4,
	CUBV_MSG_ISP_PARAMS = 5,
	CUBV_MSG_ISP_STATS = 6,
};

enum cubv_flags : uint8_t {
	CUBV_FLAG_NONE = 0x00,
	CUBV_FLAG_KEYFRAME = 0x01,
	CUBV_FLAG_MOCK_SOURCE = 0x02,
};

enum cubv_codec : uint32_t {
	CUBV_CODEC_JSON = 0,
	CUBV_CODEC_H264_ANNEXB = 1,
	CUBV_CODEC_H265_ANNEXB = 2,
	CUBV_CODEC_NV12_RAW = 3,
	CUBV_CODEC_RGB24_RAW = 4,
};

struct cubv_header {
	uint8_t magic[4];
	uint8_t version;
	uint8_t msg_type;
	uint8_t cam_id;
	uint8_t flags;
	uint64_t seq;
	uint64_t timestamp_us;
	uint32_t codec;
	uint32_t payload_len;
};

static_assert(sizeof(cubv_header) == 32, "cubv_header must be 32 bytes");

struct cubv_detection {
	double x1;
	double y1;
	double x2;
	double y2;
	double score;
	int class_id;
	const char *label;
};

struct stream_cfg {
	const char *board = "a7z";
	const char *codec_name = "h264";
	const char *cam_name = "CSI-R";
	const char *position = "right";
	const char *cap_dev = "/dev/video0";
	const char *cap_dev2 = nullptr;
	const char *enc_dev = "/dev/video6";
	const char *isp_params_dev = "/dev/video2";
	const char *isp_params_dev2 = "/dev/video4";
	const char *sensor_subdev = "/dev/v4l-subdev7";
	const char *sensor_subdev2 = "/dev/v4l-subdev3";
	const char *vcm_i2c = "/dev/i2c-3";
	const char *vcm_i2c2 = "/dev/i2c-4";
	const char *npu_model = nullptr;
	bool detect_cpu = false;
	int npu_cpu = 2; /* Default A55 CPU 2 so both A76 cores (CPU 6 & CPU 7) stay free */
	uint8_t cam_id = 0;
	uint16_t port = 5555;
	uint32_t width = 1920;
	uint32_t height = 1080;
	uint32_t fps = 30;
	uint32_t bitrate_kbps = 2000;
	uint32_t gop = 30;
	int qp = 18;
	int max_frames = 0;
	int mock_isp_stall_ms = 0;
};

uint64_t monotonic_us()
{
	timespec ts{};
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return static_cast<uint64_t>(ts.tv_sec) * 1000000ULL +
	       static_cast<uint64_t>(ts.tv_nsec / 1000L);
}

void put_le32(uint8_t *dst, uint32_t v)
{
	dst[0] = static_cast<uint8_t>(v & 0xFFu);
	dst[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
	dst[2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
	dst[3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
}

void put_le64(uint8_t *dst, uint64_t v)
{
	put_le32(dst, static_cast<uint32_t>(v & 0xFFFFFFFFu));
	put_le32(dst + 4, static_cast<uint32_t>(v >> 32));
}

uint32_t get_le32(const uint8_t *src)
{
	return static_cast<uint32_t>(src[0]) |
	       (static_cast<uint32_t>(src[1]) << 8) |
	       (static_cast<uint32_t>(src[2]) << 16) |
	       (static_cast<uint32_t>(src[3]) << 24);
}

uint64_t get_le64(const uint8_t *src)
{
	return static_cast<uint64_t>(get_le32(src)) |
	       (static_cast<uint64_t>(get_le32(src + 4)) << 32);
}

void cubv_encode_header(uint8_t out[32], const cubv_header &h)
{
	out[0] = h.magic[0];
	out[1] = h.magic[1];
	out[2] = h.magic[2];
	out[3] = h.magic[3];
	out[4] = h.version;
	out[5] = h.msg_type;
	out[6] = h.cam_id;
	out[7] = h.flags;
	put_le64(out + 8, h.seq);
	put_le64(out + 16, h.timestamp_us);
	put_le32(out + 24, h.codec);
	put_le32(out + 28, h.payload_len);
}

int cubv_decode_header(const uint8_t raw[32], cubv_header &h)
{
	std::memcpy(h.magic, raw, 4);
	if (h.magic[0] != CUBV_MAGIC0 || h.magic[1] != CUBV_MAGIC1 ||
	    h.magic[2] != CUBV_MAGIC2 || h.magic[3] != CUBV_MAGIC3)
		return -EINVAL;
	h.version = raw[4];
	if (h.version != CUBV_VERSION)
		return -EPROTONOSUPPORT;
	h.msg_type = raw[5];
	h.cam_id = raw[6];
	h.flags = raw[7];
	h.seq = get_le64(raw + 8);
	h.timestamp_us = get_le64(raw + 16);
	h.codec = get_le32(raw + 24);
	h.payload_len = get_le32(raw + 28);
	if (h.payload_len > CUBV_MAX_PAYLOAD)
		return -EMSGSIZE;
	return 0;
}

int writev_all(int fd, iovec *iov, int iovcnt)
{
	int idx = 0;
	while (idx < iovcnt) {
		ssize_t n = writev(fd, &iov[idx], iovcnt - idx);
		if (n < 0) {
			if (errno == EINTR)
				continue;
			return -errno;
		}
		if (n == 0)
			return -EPIPE;

		size_t rem = static_cast<size_t>(n);
		while (idx < iovcnt && rem >= iov[idx].iov_len) {
			rem -= iov[idx].iov_len;
			idx++;
		}
		if (idx < iovcnt && rem > 0) {
			iov[idx].iov_base = static_cast<uint8_t *>(iov[idx].iov_base) + rem;
			iov[idx].iov_len -= rem;
		}
	}
	return 0;
}

int cubv_send_packet_fd(int fd, uint8_t msg_type, uint8_t cam_id, uint8_t flags,
			uint64_t seq, uint64_t ts_us, uint32_t codec,
			const void *payload, uint32_t payload_len)
{
	if (payload_len > CUBV_MAX_PAYLOAD)
		return -EMSGSIZE;

	cubv_header hdr{};
	hdr.magic[0] = CUBV_MAGIC0;
	hdr.magic[1] = CUBV_MAGIC1;
	hdr.magic[2] = CUBV_MAGIC2;
	hdr.magic[3] = CUBV_MAGIC3;
	hdr.version = CUBV_VERSION;
	hdr.msg_type = msg_type;
	hdr.cam_id = cam_id;
	hdr.flags = flags;
	hdr.seq = seq;
	hdr.timestamp_us = ts_us;
	hdr.codec = codec;
	hdr.payload_len = payload_len;

	uint8_t raw[32];
	cubv_encode_header(raw, hdr);

	iovec iov[2] = {
		{ raw, sizeof(raw) },
		{ const_cast<void *>(payload), payload_len },
	};
	return writev_all(fd, iov, payload_len > 0 ? 2 : 1);
}

int cubv_format_hello_json(char *json, size_t json_sz, uint8_t flags,
			   const char *source, const stream_cfg &cfg)
{
	const char *sensor_name = (std::strcmp(cfg.board, "a7z") == 0) ? "imx214" : "ov5647";
	int n = 0;
	if (cfg.cap_dev2 && cfg.cap_dev2[0]) {
		n = std::snprintf(
			json, json_sz,
			"{\"bitrate_kbps\":%u,\"board\":\"%s\",\"cameras\":["
			"{\"bitrate_kbps\":%u,\"cam_id\":0,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,"
			"\"name\":\"CSI-R\",\"position\":\"right\",\"sensor\":\"%s\",\"width\":%u},"
			"{\"bitrate_kbps\":%u,\"cam_id\":1,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,"
			"\"name\":\"CSI-L\",\"position\":\"left\",\"sensor\":\"%s\",\"width\":%u}"
			"],\"codec\":\"%s\",\"mock\":%s,\"protocol\":\"CUBV/1\",\"sensor\":\"%s\",\"source\":\"%s\"}",
			cfg.bitrate_kbps, cfg.board,
			cfg.bitrate_kbps, cfg.codec_name, cfg.fps, cfg.height, sensor_name, cfg.width,
			cfg.bitrate_kbps, cfg.codec_name, cfg.fps, cfg.height, sensor_name, cfg.width,
			cfg.codec_name, (flags & CUBV_FLAG_MOCK_SOURCE) ? "true" : "false",
			sensor_name, source);
	} else {
		n = std::snprintf(
			json, json_sz,
			"{\"bitrate_kbps\":%u,\"board\":\"%s\",\"cameras\":[{\"bitrate_kbps\":%u,"
			"\"cam_id\":%u,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,\"name\":\"%s\","
			"\"position\":\"%s\",\"sensor\":\"%s\",\"width\":%u}],\"codec\":\"%s\",\"mock\":%s,"
			"\"protocol\":\"CUBV/1\",\"sensor\":\"%s\",\"source\":\"%s\"}",
			cfg.bitrate_kbps, cfg.board, cfg.bitrate_kbps,
			cfg.cam_id, cfg.codec_name, cfg.fps, cfg.height, cfg.cam_name,
			cfg.position, sensor_name, cfg.width, cfg.codec_name,
			(flags & CUBV_FLAG_MOCK_SOURCE) ? "true" : "false",
			sensor_name, source);
	}
	if (n < 0 || static_cast<size_t>(n) >= json_sz)
		return -ENOBUFS;
	return n;
}

int cubv_format_detections_json(char *json, size_t json_sz, uint8_t cam_id,
				uint64_t seq, uint64_t ts_us, double infer_ms,
				const cubv_detection *dets, size_t count)
{
	int off = std::snprintf(json, json_sz, "{\"cam_id\":%u,\"detections\":[", cam_id);
	if (off < 0 || static_cast<size_t>(off) >= json_sz)
		return -ENOBUFS;

	for (size_t i = 0; i < count; i++) {
		int n = std::snprintf(
			json + off, json_sz - static_cast<size_t>(off),
			"%s{\"class_id\":%d,\"label\":\"%s\",\"score\":%.4f,"
			"\"x1\":%.4f,\"x2\":%.4f,\"y1\":%.4f,\"y2\":%.4f}",
			i > 0 ? "," : "",
			dets[i].class_id, dets[i].label, dets[i].score,
			dets[i].x1, dets[i].x2, dets[i].y1, dets[i].y2);
		if (n < 0 || static_cast<size_t>(off + n) >= json_sz)
			return -ENOBUFS;
		off += n;
	}
	int tail = std::snprintf(
		json + off, json_sz - static_cast<size_t>(off),
		"],\"infer_ms\":%.2f,\"seq\":%llu,\"timestamp_us\":%llu}",
		infer_ms,
		static_cast<unsigned long long>(seq),
		static_cast<unsigned long long>(ts_us));
	if (tail < 0 || static_cast<size_t>(off + tail) >= json_sz)
		return -ENOBUFS;
	return off + tail;
}

/* ---- Precomputed LUT + ARM64 NEON NV12 -> 300x300 RGB888 converter ---- */

struct Nv12Resizer300 {
	uint32_t cached_w = 0;
	uint32_t cached_h = 0;
	std::array<uint16_t, 300> sx{};
	std::array<uint16_t, 300> sx_uv{};
	std::array<uint16_t, 300> sy{};

	void prepare(uint32_t w, uint32_t h)
	{
		if (w == cached_w && h == cached_h)
			return;
		cached_w = w;
		cached_h = h;
		for (uint32_t i = 0; i < 300; i++) {
			uint32_t x = (i * w) / 300u;
			uint32_t y = (i * h) / 300u;
			sx[i] = static_cast<uint16_t>(x);
			sx_uv[i] = static_cast<uint16_t>(x & ~1u);
			sy[i] = static_cast<uint16_t>(y);
		}
	}

	void convert(const uint8_t *nv12, uint32_t w, uint32_t h, uint8_t *rgb_out)
	{
		prepare(w, h);
		const uint8_t *uv_plane = nv12 + static_cast<size_t>(w) * h;

		for (uint32_t y = 0; y < 300; y++) {
			const uint32_t src_y = sy[y];
			const uint8_t *y_row = nv12 + static_cast<size_t>(src_y) * w;
			const uint8_t *uv_row = uv_plane + static_cast<size_t>(src_y >> 1) * w;
			uint8_t *dst = rgb_out + static_cast<size_t>(y) * 300u * 3u;

			uint32_t x = 0;
#if defined(__aarch64__)
			const int16x8_t v128 = vdupq_n_s16(128);
			for (; x + 8 <= 300; x += 8) {
				uint8_t y_tmp[8];
				uint8_t u_tmp[8];
				uint8_t v_tmp[8];
				for (uint32_t k = 0; k < 8; k++) {
					y_tmp[k] = y_row[sx[x + k]];
					const uint16_t uv_off = sx_uv[x + k];
					u_tmp[k] = uv_row[uv_off];
					v_tmp[k] = uv_row[uv_off + 1u];
				}
				int16x8_t Y = vreinterpretq_s16_u16(vmovl_u8(vld1_u8(y_tmp)));
				int16x8_t U = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(vld1_u8(u_tmp))), v128);
				int16x8_t V = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(vld1_u8(v_tmp))), v128);

				/* 454 * 127 does not fit in 16 bits: multiply in 32, narrow after >> 8 */
				const int16x4_t ul = vget_low_s16(U), uh = vget_high_s16(U);
				const int16x4_t vl = vget_low_s16(V), vh = vget_high_s16(V);
				const int16x8_t dr = vcombine_s16(
					vshrn_n_s32(vmull_n_s16(vl, 359), 8),
					vshrn_n_s32(vmull_n_s16(vh, 359), 8));
				const int16x8_t dg = vcombine_s16(
					vshrn_n_s32(vmlal_n_s16(vmull_n_s16(ul, 88), vl, 183), 8),
					vshrn_n_s32(vmlal_n_s16(vmull_n_s16(uh, 88), vh, 183), 8));
				const int16x8_t db = vcombine_s16(
					vshrn_n_s32(vmull_n_s16(ul, 454), 8),
					vshrn_n_s32(vmull_n_s16(uh, 454), 8));
				const int16x8_t r16 = vaddq_s16(Y, dr);
				const int16x8_t g16 = vsubq_s16(Y, dg);
				const int16x8_t b16 = vaddq_s16(Y, db);

				uint8x8x3_t rgb_vec;
				rgb_vec.val[0] = vqmovun_s16(r16);
				rgb_vec.val[1] = vqmovun_s16(g16);
				rgb_vec.val[2] = vqmovun_s16(b16);
				vst3_u8(dst + x * 3u, rgb_vec);
			}
#endif
			for (; x < 300; x++) {
				const int Y = y_row[sx[x]];
				const uint16_t uv_off = sx_uv[x];
				const int U = static_cast<int>(uv_row[uv_off]) - 128;
				const int V = static_cast<int>(uv_row[uv_off + 1u]) - 128;
				int R = Y + ((359 * V) >> 8);
				int G = Y - ((88 * U + 183 * V) >> 8);
				int B = Y + ((454 * U) >> 8);
				dst[x * 3u + 0u] = static_cast<uint8_t>(std::clamp(R, 0, 255));
				dst[x * 3u + 1u] = static_cast<uint8_t>(std::clamp(G, 0, 255));
				dst[x * 3u + 2u] = static_cast<uint8_t>(std::clamp(B, 0, 255));
			}
		}
	}
};

/* Every (Y, U, V) through convert() against the scalar formula of the C streamer */
int run_selftest_nv12()
{
	constexpr uint32_t dim = 600; /* 2:1, so each output pixel has its own UV pair */
	constexpr uint32_t total = 1u << 24;
	std::vector<uint8_t> nv12(dim * dim * 3u / 2u);
	std::vector<uint8_t> rgb(300u * 300u * 3u);
	Nv12Resizer300 resizer;
	uint64_t bad = 0;

	for (uint32_t base = 0; base < total; base += 90000u) {
		for (uint32_t i = 0; i < 90000u; i++) {
			const uint32_t c = (base + i) % total;
			const uint32_t ox = i % 300u, oy = i / 300u;
			nv12[oy * 2u * dim + ox * 2u] = static_cast<uint8_t>(c >> 16);
			nv12[(dim + oy) * dim + ox * 2u] = static_cast<uint8_t>(c >> 8);
			nv12[(dim + oy) * dim + ox * 2u + 1u] = static_cast<uint8_t>(c);
		}
		resizer.convert(nv12.data(), dim, dim, rgb.data());
		for (uint32_t i = 0; i < 90000u; i++) {
			const uint32_t c = (base + i) % total;
			const int Y = static_cast<int>(c >> 16);
			const int U = static_cast<int>((c >> 8) & 0xFFu) - 128;
			const int V = static_cast<int>(c & 0xFFu) - 128;
			const int want[3] = {
				std::clamp(Y + ((359 * V) >> 8), 0, 255),
				std::clamp(Y - ((88 * U + 183 * V) >> 8), 0, 255),
				std::clamp(Y + ((454 * U) >> 8), 0, 255),
			};
			const uint8_t *got = &rgb[i * 3u];
			if (got[0] == want[0] && got[1] == want[1] && got[2] == want[2])
				continue;
			if (bad++ == 0)
				std::fprintf(stderr,
					     "nv12 mismatch: YUV=(%d,%d,%d) got (%d,%d,%d) want (%d,%d,%d)\n",
					     Y, U + 128, V + 128, got[0], got[1], got[2],
					     want[0], want[1], want[2]);
		}
	}
#if defined(__aarch64__)
	const char *path = "neon";
#else
	const char *path = "scalar";
#endif
	std::printf("{\"nv12_path\":\"%s\",\"mismatches\":%llu}\n", path,
		    static_cast<unsigned long long>(bad));
	return bad ? 1 : 0;
}

/* ---- Zero-heap-allocation TX message & concurrent_channel ---- */

constexpr size_t TX_QUEUE_CAP = 24;
constexpr size_t JSON_POOL_SLOTS = 16;
constexpr size_t JSON_SLOT_BYTES = 2048;

struct JsonSlotPool {
	std::array<std::array<uint8_t, JSON_SLOT_BYTES>, JSON_POOL_SLOTS> bufs{};
	std::atomic<uint32_t> free_mask{ (1u << JSON_POOL_SLOTS) - 1u };

	int acquire() noexcept
	{
		uint32_t mask = free_mask.load(std::memory_order_relaxed);
		while (mask != 0) {
			int idx = __builtin_ctz(mask);
			uint32_t next = mask & ~(1u << idx);
			if (free_mask.compare_exchange_weak(
				    mask, next,
				    std::memory_order_acquire,
				    std::memory_order_relaxed))
				return idx;
		}
		return -1;
	}

	void release(uint32_t idx) noexcept
	{
		if (idx < JSON_POOL_SLOTS)
			free_mask.fetch_or(1u << idx, std::memory_order_release);
	}

	static void release_cb(void *owner, uint32_t idx) noexcept
	{
		static_cast<JsonSlotPool *>(owner)->release(idx);
	}
};

struct TxItem {
	uint8_t msg_type = 0;
	uint8_t cam_id = 0;
	uint8_t flags = 0;
	uint64_t seq = 0;
	uint64_t ts_us = 0;
	uint32_t codec = 0;
	uint32_t payload_len = 0;
	const uint8_t *payload_ptr = nullptr;
	void (*release_fn)(void *owner, uint32_t idx) noexcept = nullptr;
	void *release_owner = nullptr;
	uint32_t release_idx = 0;

	void release() noexcept
	{
		if (release_fn) {
			auto fn = release_fn;
			release_fn = nullptr;
			fn(release_owner, release_idx);
		}
	}
};

using TxChannel = asio::experimental::concurrent_channel<void(error_code, TxItem)>;

struct TxItemGuard {
	TxItem &item;
	~TxItemGuard() { item.release(); }
};

bool json_get_double(const char *json, const char *key, double *out)
{
	char pat[64];
	std::snprintf(pat, sizeof(pat), "\"%s\"", key);
	const char *p = std::strstr(json, pat);
	if (!p)
		return false;
	p = std::strchr(p + std::strlen(pat), ':');
	if (!p)
		return false;
	p++;
	while (*p == ' ' || *p == '\t')
		p++;
	char *end = nullptr;
	double v = std::strtod(p, &end);
	if (end == p)
		return false;
	*out = v;
	return true;
}

int run_selftest(const char *out_path, const stream_cfg &cfg)
{
	int fd = STDOUT_FILENO;
	if (out_path && std::strcmp(out_path, "-") != 0) {
		fd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
		if (fd < 0) {
			std::perror("open selftest output");
			return 1;
		}
	}

	char hello_json[768];
	int hn = cubv_format_hello_json(hello_json, sizeof(hello_json), CUBV_FLAG_NONE, "board-asio-cpp20", cfg);
	int rc = (hn > 0)
		? cubv_send_packet_fd(fd, CUBV_MSG_HELLO, CUBV_GLOBAL_CAM, CUBV_FLAG_NONE,
				      0, monotonic_us(), CUBV_CODEC_JSON, hello_json, static_cast<uint32_t>(hn))
		: hn;

	if (rc == 0) {
		static constexpr uint8_t sample_h264[] = { 0x00, 0x00, 0x00, 0x01, 0x65, 0x88, 0x84, 0x21 };
		rc = cubv_send_packet_fd(fd, CUBV_MSG_VIDEO_FRAME, cfg.cam_id, CUBV_FLAG_KEYFRAME,
					 42, 123456789ULL, CUBV_CODEC_H264_ANNEXB,
					 sample_h264, sizeof(sample_h264));
	}
	if (rc == 0) {
		static constexpr uint8_t sample_h265[] = { 0x00, 0x00, 0x00, 0x01, 0x26, 0x01, 0xAF, 0x08 };
		rc = cubv_send_packet_fd(fd, CUBV_MSG_VIDEO_FRAME, cfg.cam_id, CUBV_FLAG_KEYFRAME,
					 43, 123490122ULL, CUBV_CODEC_H265_ANNEXB,
					 sample_h265, sizeof(sample_h265));
	}
	if (rc == 0) {
		const cubv_detection det{ 0.125, 0.25, 0.625, 0.75, 0.93, 1, "drone" };
		char djson[512];
		int dn = cubv_format_detections_json(djson, sizeof(djson), cfg.cam_id, 42, 123456789ULL, 5.25, &det, 1);
		rc = (dn > 0)
			? cubv_send_packet_fd(fd, CUBV_MSG_DETECTIONS, cfg.cam_id, CUBV_FLAG_NONE,
					      42, 123456789ULL, CUBV_CODEC_JSON, djson, static_cast<uint32_t>(dn))
			: dn;
	}

	if (fd != STDOUT_FILENO)
		close(fd);
	if (rc < 0) {
		std::fprintf(stderr, "selftest write failed: %s\n", std::strerror(-rc));
		return 1;
	}
	return 0;
}

/* ---- Localhost TCP + Coroutine + NV12->RGB300 Benchmark Mode (--bench-local) ---- */

/*
 * Ends a stream from any cause: --max-frames, a camera error or a lost client.
 * Runs on the reactor thread only. Every coroutine must finish by itself so that
 * io.run() returns while the buffers they use still exist.
 */
struct StreamSession {
	static constexpr std::chrono::milliseconds DRAIN_LIMIT{ 1000 };

	tcp::socket &sock;
	TxChannel &tx_ch;
	std::atomic<bool> &stop_flag;
	asio::steady_timer stats_timer;
	asio::steady_timer drain_timer;
	std::function<void()> cancel_cameras;
	bool stopping = false;
	bool writer_done = false;

	StreamSession(asio::io_context &io, tcp::socket &s, TxChannel &ch,
		      std::atomic<bool> &sf)
		: sock(s), tx_ch(ch), stop_flag(sf), stats_timer(io), drain_timer(io) {}

	void close_socket()
	{
		error_code ig;
		sock.shutdown(tcp::socket::shutdown_both, ig);
		sock.close(ig);
	}

	void begin_stop()
	{
		if (stopping)
			return;
		stopping = true;
		stop_flag.store(true);
		/*
		 * cancel() must come before close(): on a closed channel it handles
		 * a waiting sender as a receiver. Queued packets stay readable.
		 */
		tx_ch.cancel();
		tx_ch.close();
		if (cancel_cameras)
			cancel_cameras();
		stats_timer.cancel();
		if (writer_done)
			return;
		/* The writer sends what is queued, but a stalled client cannot hold us */
		drain_timer.expires_after(DRAIN_LIMIT);
		drain_timer.async_wait([this](error_code ec) {
			if (!ec)
				close_socket();
		});
	}

	void writer_finished()
	{
		writer_done = true;
		drain_timer.cancel();
		close_socket(); /* Also ends the control RX coroutine */
		begin_stop();
	}
};

struct IspRequest {
	int blc = 264;
	double r_gain = 1.05;
	double g_gain = 1.0;
	double b_gain = 2.65;
	int exposure_us = 36000;
	double analog_gain = 10.0;
	int test_pattern = -1;	/* < 0: leave as is */
	int focus = -1;		/* < 0: leave as is */
};

/* Runs the blocking ISP/sensor/VCM ioctls off the reactor; newest request per camera wins */
class IspWorker {
public:
	using ApplyFn = std::function<void(size_t cam, const IspRequest &req)>;

	explicit IspWorker(ApplyFn fn) : apply_(std::move(fn)), thread_([this]() { run(); }) {}
	~IspWorker() { stop(); }
	IspWorker(const IspWorker &) = delete;
	IspWorker &operator=(const IspWorker &) = delete;

	void submit(size_t cam, IspRequest req)
	{
		{
			std::lock_guard<std::mutex> lk(mtx_);
			live_[cam] = req;
			if (pending_[cam]) {
				if (req.focus < 0)
					req.focus = pending_[cam]->focus;
				if (req.test_pattern < 0)
					req.test_pattern = pending_[cam]->test_pattern;
			}
			pending_[cam] = req;
		}
		cv_.notify_one();
	}

	/* After STREAMON: the client's settings if it already sent some, else defaults */
	void camera_started(size_t cam)
	{
		IspRequest req{};
		{
			std::lock_guard<std::mutex> lk(mtx_);
			if (live_[cam])
				req = *live_[cam];
			pending_[cam] = req;
		}
		cv_.notify_one();
	}

	void stop()
	{
		{
			std::lock_guard<std::mutex> lk(mtx_);
			stop_ = true;
		}
		cv_.notify_one();
		if (thread_.joinable())
			thread_.join();
	}

private:
	void run()
	{
		std::unique_lock<std::mutex> lk(mtx_);
		for (;;) {
			cv_.wait(lk, [this]() { return stop_ || pending_[0] || pending_[1]; });
			for (size_t cam = 0; cam < pending_.size(); cam++) {
				if (stop_)
					return;
				if (!pending_[cam])
					continue;
				const IspRequest req = *pending_[cam];
				pending_[cam].reset();
				lk.unlock();
				apply_(cam, req);
				lk.lock();
			}
		}
	}

	ApplyFn apply_;
	std::mutex mtx_;
	std::condition_variable cv_;
	std::array<std::optional<IspRequest>, 2> pending_{};
	std::array<std::optional<IspRequest>, 2> live_{};
	bool stop_ = false;
	std::thread thread_; /* Last: starts after the members above exist */
};

/* Sends until the channel is closed and empty, or the socket fails */
asio::awaitable<void> tx_writer_coro(tcp::socket &sock, TxChannel &tx_ch)
{
	for (;;) {
		auto [ec, item] = co_await tx_ch.async_receive(asio::as_tuple(asio::use_awaitable));
		TxItemGuard guard{ item };
		if (ec)
			break;

		cubv_header hdr{};
		hdr.magic[0] = CUBV_MAGIC0;
		hdr.magic[1] = CUBV_MAGIC1;
		hdr.magic[2] = CUBV_MAGIC2;
		hdr.magic[3] = CUBV_MAGIC3;
		hdr.version = CUBV_VERSION;
		hdr.msg_type = item.msg_type;
		hdr.cam_id = item.cam_id;
		hdr.flags = item.flags;
		hdr.seq = item.seq;
		hdr.timestamp_us = item.ts_us;
		hdr.codec = item.codec;
		hdr.payload_len = item.payload_len;

		uint8_t raw[32];
		cubv_encode_header(raw, hdr);

		if (item.payload_len > 0 && item.payload_ptr != nullptr) {
			std::array<asio::const_buffer, 2> bufs = {
				asio::buffer(raw, sizeof(raw)),
				asio::buffer(item.payload_ptr, item.payload_len),
			};
			auto [wec, written] = co_await asio::async_write(
				sock, bufs, asio::as_tuple(asio::use_awaitable));
			(void)written;
			if (wec)
				break;
		} else {
			auto [wec, written] = co_await asio::async_write(
				sock, asio::buffer(raw, sizeof(raw)),
				asio::as_tuple(asio::use_awaitable));
			(void)written;
			if (wec)
				break;
		}
	}
}

int run_mock_tcp_server(const stream_cfg &cfg)
{
	asio::io_context io{ 1 };
	tcp::acceptor acc(io, tcp::endpoint(tcp::v4(), cfg.port));
	acc.set_option(tcp::acceptor::reuse_address(true));
	const uint16_t bound_port = acc.local_endpoint().port();
	std::printf("LISTENING %u\n", bound_port);
	std::fflush(stdout);

	tcp::socket sock(io);
	acc.accept(sock);
	sock.set_option(tcp::no_delay(true));
	sock.set_option(asio::socket_base::send_buffer_size(64 * 1024));

	char hello_json[768];
	int hn = cubv_format_hello_json(hello_json, sizeof(hello_json), CUBV_FLAG_MOCK_SOURCE, "asio-mock", cfg);
	if (hn < 0)
		return 1;
	if (cubv_send_packet_fd(sock.native_handle(), CUBV_MSG_HELLO, CUBV_GLOBAL_CAM,
				CUBV_FLAG_MOCK_SOURCE, 0, monotonic_us(),
				CUBV_CODEC_JSON, hello_json, static_cast<uint32_t>(hn)) < 0)
		return 1;

	std::atomic<bool> stop_flag{ false };
	std::atomic<uint32_t> isp_rx_count{ 0 };
	TxChannel tx_ch{ io, TX_QUEUE_CAP };
	StreamSession session{ io, sock, tx_ch, stop_flag };
	IspWorker isp([&cfg](size_t, const IspRequest &) {
		std::this_thread::sleep_for(std::chrono::milliseconds(cfg.mock_isp_stall_ms));
	});
	JsonSlotPool json_pool;

	const int total_frames = (cfg.max_frames > 0) ? cfg.max_frames : 30;
	static constexpr size_t MOCK_RING = 8;
	std::array<std::vector<uint8_t>, MOCK_RING> cam0_bufs;
	std::array<std::vector<uint8_t>, MOCK_RING> cam1_bufs;
	for (size_t i = 0; i < MOCK_RING; i++) {
		cam0_bufs[i].assign(32768, static_cast<uint8_t>(0xA0u + i));
		cam1_bufs[i].assign(24576, static_cast<uint8_t>(0xB0u + i));
	}

	struct MockRingState {
		std::atomic<uint32_t> free_mask{ (1u << MOCK_RING) - 1u };
		asio::steady_timer wake_timer;
		explicit MockRingState(asio::io_context &ctx)
			: wake_timer(ctx, asio::steady_timer::time_point::max()) {}

		static void release_cb(void *owner, uint32_t idx) noexcept
		{
			auto *st = static_cast<MockRingState *>(owner);
			st->free_mask.fetch_or(1u << idx, std::memory_order_release);
			st->wake_timer.cancel();
		}
	};

	MockRingState ring0{ io };
	MockRingState ring1{ io };
	std::atomic<int> cams_done{ 0 };
	const int num_cams = (cfg.cap_dev2 && cfg.cap_dev2[0]) ? 2 : 1;

	asio::co_spawn(
		io,
		[&]() -> asio::awaitable<void> {
			co_await tx_writer_coro(sock, tx_ch);
			session.writer_finished();
		},
		asio::detached);

	/* RX control coroutine: receives live ISP_PARAMS asynchronously while video streams */
	asio::co_spawn(
		io,
		[&]() -> asio::awaitable<void> {
			std::vector<char> rx_buf;
			while (!stop_flag.load(std::memory_order_relaxed)) {
				uint8_t raw[32];
				auto [ec, n] = co_await asio::async_read(
					sock, asio::buffer(raw, sizeof(raw)),
					asio::as_tuple(asio::use_awaitable));
				(void)n;
				if (ec)
					break;
				cubv_header hdr{};
				if (cubv_decode_header(raw, hdr) < 0 || hdr.payload_len > 65536u)
					break;
				rx_buf.resize(hdr.payload_len + 1u);
				if (hdr.payload_len > 0) {
					auto [pec, pn] = co_await asio::async_read(
						sock, asio::buffer(rx_buf.data(), hdr.payload_len),
						asio::as_tuple(asio::use_awaitable));
					(void)pn;
					if (pec)
						break;
				}
				rx_buf[hdr.payload_len] = '\0';
				if (hdr.msg_type == CUBV_MSG_ISP_PARAMS) {
					double blc = 264.0;
					json_get_double(rx_buf.data(), "blc", &blc);
					isp.submit(0, IspRequest{});
					isp_rx_count.fetch_add(1u, std::memory_order_relaxed);
					int slot = json_pool.acquire();
					if (slot >= 0) {
						char *sbuf = reinterpret_cast<char *>(json_pool.bufs[slot].data());
						int sn = std::snprintf(
							sbuf, JSON_SLOT_BYTES,
							"{\"isp_ack\":%u,\"blc\":%d,\"cpu_pct\":4.2,\"temp_c\":33.5,\"codec\":\"%s\",\"qp\":%d}",
							isp_rx_count.load(std::memory_order_relaxed),
							static_cast<int>(blc),
							cfg.codec_name, cfg.qp);
						if (sn > 0) {
							TxItem st{};
							st.msg_type = CUBV_MSG_STATS;
							st.cam_id = 0;
							st.flags = CUBV_FLAG_MOCK_SOURCE;
							st.seq = hdr.seq;
							st.ts_us = monotonic_us();
							st.codec = CUBV_CODEC_JSON;
							st.payload_len = static_cast<uint32_t>(sn);
							st.payload_ptr = json_pool.bufs[slot].data();
							st.release_fn = &JsonSlotPool::release_cb;
							st.release_owner = &json_pool;
							st.release_idx = static_cast<uint32_t>(slot);
							if (!tx_ch.try_send(error_code{}, st))
								st.release();
						} else {
							json_pool.release(static_cast<uint32_t>(slot));
						}
					}
				}
			}
		},
		asio::detached);

	auto spawn_mock_cam = [&](uint8_t cid,
				  std::array<std::vector<uint8_t>, MOCK_RING> &pool,
				  MockRingState &ring) {
		asio::co_spawn(
			io,
			[&, cid]() -> asio::awaitable<void> {
				for (int seq = 0; seq < total_frames && !stop_flag.load(std::memory_order_relaxed); seq++) {
					uint32_t mask = 0;
					while ((mask = ring.free_mask.load(std::memory_order_acquire)) == 0 &&
					       !stop_flag.load(std::memory_order_relaxed)) {
						ring.wake_timer.expires_after(std::chrono::milliseconds(5));
						(void)co_await ring.wake_timer.async_wait(
							asio::as_tuple(asio::use_awaitable));
					}
					if (stop_flag.load(std::memory_order_relaxed))
						break;
					const uint32_t idx = static_cast<uint32_t>(__builtin_ctz(mask));
					ring.free_mask.fetch_and(~(1u << idx), std::memory_order_acq_rel);

					TxItem item{};
					item.msg_type = CUBV_MSG_VIDEO_FRAME;
					item.cam_id = cid;
					item.flags = CUBV_FLAG_KEYFRAME | CUBV_FLAG_MOCK_SOURCE;
					item.seq = static_cast<uint64_t>(seq);
					item.ts_us = monotonic_us();
					item.codec = (std::strcmp(cfg.codec_name, "h265") == 0)
						? CUBV_CODEC_H265_ANNEXB
						: CUBV_CODEC_H264_ANNEXB;
					item.payload_len = static_cast<uint32_t>(pool[idx].size());
					item.payload_ptr = pool[idx].data();
					item.release_fn = &MockRingState::release_cb;
					item.release_owner = &ring;
					item.release_idx = idx;

					auto [sec] = co_await tx_ch.async_send(
						error_code{}, item, asio::as_tuple(asio::use_awaitable));
					if (sec) {
						item.release();
						break;
					}
				}
				if (cams_done.fetch_add(1) + 1 >= num_cams)
					session.begin_stop();
			},
			asio::detached);
	};

	spawn_mock_cam(0, cam0_bufs, ring0);
	if (num_cams == 2)
		spawn_mock_cam(1, cam1_bufs, ring1);

	/* Simulated NPU worker thread posting detections concurrently into concurrent_channel */
	std::thread npu_mock([&]() {
		const cubv_detection det{ 0.1, 0.2, 0.5, 0.7, 0.91, 62, "tv" };
		for (int i = 0; i < total_frames / 3 && !stop_flag.load(std::memory_order_relaxed); i++) {
			int slot = json_pool.acquire();
			if (slot >= 0) {
				char *jbuf = reinterpret_cast<char *>(json_pool.bufs[slot].data());
				int jn = cubv_format_detections_json(
					jbuf, JSON_SLOT_BYTES, 0, static_cast<uint64_t>(i),
					monotonic_us(), 3.60, &det, 1);
				if (jn > 0) {
					TxItem ditem{};
					ditem.msg_type = CUBV_MSG_DETECTIONS;
					ditem.cam_id = 0;
					ditem.flags = CUBV_FLAG_MOCK_SOURCE;
					ditem.seq = static_cast<uint64_t>(i);
					ditem.ts_us = monotonic_us();
					ditem.codec = CUBV_CODEC_JSON;
					ditem.payload_len = static_cast<uint32_t>(jn);
					ditem.payload_ptr = json_pool.bufs[slot].data();
					ditem.release_fn = &JsonSlotPool::release_cb;
					ditem.release_owner = &json_pool;
					ditem.release_idx = static_cast<uint32_t>(slot);
					if (!tx_ch.try_send(error_code{}, ditem))
						ditem.release();
				} else {
					json_pool.release(static_cast<uint32_t>(slot));
				}
			}
			std::this_thread::sleep_for(std::chrono::microseconds(200));
		}
	});

	io.run();
	if (npu_mock.joinable())
		npu_mock.join();
	return 0;
}

int run_bench_local(int frames)
{
	if (frames <= 0)
		frames = 2000;

	/* 1. Benchmark NV12 1920x1080 -> RGB 300x300 (LUT + NEON vs legacy scalar/div) */
	const uint32_t w = 1920, h = 1080;
	std::vector<uint8_t> nv12(static_cast<size_t>(w) * h * 3u / 2u, 128u);
	for (size_t i = 0; i < nv12.size(); i += 7)
		nv12[i] = static_cast<uint8_t>((i * 31u) & 0xFFu);
	std::vector<uint8_t> rgb(300u * 300u * 3u, 0u);

	Nv12Resizer300 resizer;
	resizer.convert(nv12.data(), w, h, rgb.data());
	const int nv12_iters = 200;
	const uint64_t t_nv0 = monotonic_us();
	for (int i = 0; i < nv12_iters; i++)
		resizer.convert(nv12.data(), w, h, rgb.data());
	const double nv12_us_per_frame = static_cast<double>(monotonic_us() - t_nv0) / nv12_iters;

	/* 2. Benchmark dual-camera zero-copy Asio coroutine + concurrent_channel TCP mux */
	int sv[2];
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv) < 0) {
		std::perror("socketpair");
		return 1;
	}
	int sndbuf = 256 * 1024;
	setsockopt(sv[0], SOL_SOCKET, SO_SNDBUF, &sndbuf, sizeof(sndbuf));
	setsockopt(sv[1], SOL_SOCKET, SO_RCVBUF, &sndbuf, sizeof(sndbuf));

	std::atomic<uint64_t> rx_bytes{ 0 };
	std::atomic<uint64_t> rx_packets{ 0 };
	std::thread drain_reader([&]() {
		std::vector<uint8_t> rbuf(131072);
		for (;;) {
			uint8_t hdr_raw[32];
			size_t hoff = 0;
			while (hoff < 32) {
				ssize_t n = read(sv[1], hdr_raw + hoff, 32 - hoff);
				if (n <= 0)
					return;
				hoff += static_cast<size_t>(n);
			}
			cubv_header hdr{};
			if (cubv_decode_header(hdr_raw, hdr) < 0)
				return;
			size_t rem = hdr.payload_len;
			while (rem > 0) {
				size_t chunk = std::min(rem, rbuf.size());
				ssize_t n = read(sv[1], rbuf.data(), chunk);
				if (n <= 0)
					return;
				rem -= static_cast<size_t>(n);
			}
			rx_bytes.fetch_add(32ULL + hdr.payload_len, std::memory_order_relaxed);
			rx_packets.fetch_add(1ULL, std::memory_order_relaxed);
		}
	});

	rusage ru0{}, ru1{};
	getrusage(RUSAGE_SELF, &ru0);
	const uint64_t t0 = monotonic_us();

	{
		asio::io_context io{ 1 };
		asio::generic::stream_protocol::socket asock(
			io, asio::generic::stream_protocol(AF_UNIX, SOCK_STREAM), sv[0]);
		asock.non_blocking(true);

		std::atomic<bool> stop_flag{ false };
		TxChannel tx_ch{ io, TX_QUEUE_CAP };

		static constexpr size_t RING = 8;
		std::array<std::vector<uint8_t>, RING> pool0, pool1;
		for (size_t i = 0; i < RING; i++) {
			pool0[i].assign(32768, 0x5Au);
			pool1[i].assign(32768, 0xA5u);
		}

		struct BenchRing {
			std::atomic<uint32_t> free_mask{ (1u << RING) - 1u };
			asio::steady_timer wake;
			explicit BenchRing(asio::io_context &ctx)
				: wake(ctx, asio::steady_timer::time_point::max()) {}
			static void release_cb(void *owner, uint32_t idx) noexcept
			{
				auto *r = static_cast<BenchRing *>(owner);
				r->free_mask.fetch_or(1u << idx, std::memory_order_release);
				r->wake.cancel();
			}
		};
		BenchRing r0{ io }, r1{ io };
		std::atomic<int> done{ 0 };

		asio::co_spawn(
			io,
			[&]() -> asio::awaitable<void> {
				while (!stop_flag.load(std::memory_order_relaxed)) {
					auto [ec, item] = co_await tx_ch.async_receive(
						asio::as_tuple(asio::use_awaitable));
					TxItemGuard g{ item };
					if (ec)
						break;
					cubv_header hdr{};
					hdr.magic[0] = CUBV_MAGIC0;
					hdr.magic[1] = CUBV_MAGIC1;
					hdr.magic[2] = CUBV_MAGIC2;
					hdr.magic[3] = CUBV_MAGIC3;
					hdr.version = CUBV_VERSION;
					hdr.msg_type = item.msg_type;
					hdr.cam_id = item.cam_id;
					hdr.flags = item.flags;
					hdr.seq = item.seq;
					hdr.timestamp_us = item.ts_us;
					hdr.codec = item.codec;
					hdr.payload_len = item.payload_len;
					uint8_t raw[32];
					cubv_encode_header(raw, hdr);
					std::array<asio::const_buffer, 2> bufs = {
						asio::buffer(raw, 32),
						asio::buffer(item.payload_ptr, item.payload_len),
					};
					auto [wec, wn] = co_await asio::async_write(
						asock, bufs, asio::as_tuple(asio::use_awaitable));
					(void)wn;
					if (wec)
						break;
				}
			},
			asio::detached);

		auto prod = [&](uint8_t cid, std::array<std::vector<uint8_t>, RING> &pool, BenchRing &ring) {
			asio::co_spawn(
				io,
				[&, cid]() -> asio::awaitable<void> {
					for (int i = 0; i < frames; i++) {
						uint32_t m = 0;
						while ((m = ring.free_mask.load(std::memory_order_acquire)) == 0) {
							ring.wake.expires_after(std::chrono::milliseconds(2));
							(void)co_await ring.wake.async_wait(
								asio::as_tuple(asio::use_awaitable));
						}
						uint32_t idx = static_cast<uint32_t>(__builtin_ctz(m));
						ring.free_mask.fetch_and(~(1u << idx), std::memory_order_acq_rel);
						TxItem it{};
						it.msg_type = CUBV_MSG_VIDEO_FRAME;
						it.cam_id = cid;
						it.flags = CUBV_FLAG_KEYFRAME;
						it.seq = static_cast<uint64_t>(i);
						it.ts_us = monotonic_us();
						it.codec = CUBV_CODEC_H264_ANNEXB;
						it.payload_len = static_cast<uint32_t>(pool[idx].size());
						it.payload_ptr = pool[idx].data();
						it.release_fn = &BenchRing::release_cb;
						it.release_owner = &ring;
						it.release_idx = idx;
						auto [sec] = co_await tx_ch.async_send(
							error_code{}, it, asio::as_tuple(asio::use_awaitable));
						if (sec) {
							it.release();
							break;
						}
					}
					if (done.fetch_add(1) + 1 == 2) {
						tx_ch.close();
					}
				},
				asio::detached);
		};
		prod(0, pool0, r0);
		prod(1, pool1, r1);
		io.run();
		error_code ig;
		asock.close(ig);
	}

	drain_reader.join();
	close(sv[1]);

	const uint64_t wall_us = monotonic_us() - t0;
	getrusage(RUSAGE_SELF, &ru1);
	const uint64_t user_us =
		(static_cast<uint64_t>(ru1.ru_utime.tv_sec - ru0.ru_utime.tv_sec) * 1000000ULL) +
		static_cast<uint64_t>(ru1.ru_utime.tv_usec - ru0.ru_utime.tv_usec);
	const uint64_t sys_us =
		(static_cast<uint64_t>(ru1.ru_stime.tv_sec - ru0.ru_stime.tv_sec) * 1000000ULL) +
		static_cast<uint64_t>(ru1.ru_stime.tv_usec - ru0.ru_stime.tv_usec);
	const long ctx_sw = (ru1.ru_nvcsw - ru0.ru_nvcsw) + (ru1.ru_nivcsw - ru0.ru_nivcsw);
	const double mb_s = (static_cast<double>(rx_bytes.load()) / (1024.0 * 1024.0)) /
			    (static_cast<double>(wall_us) / 1e6);

	std::printf(
		"{\"engine\":\"cpp20-asio-coro\",\"packets\":%llu,\"bytes\":%llu,"
		"\"wall_ms\":%.2f,\"cpu_user_ms\":%.2f,\"cpu_sys_ms\":%.2f,"
		"\"ctx_switches\":%ld,\"throughput_mb_s\":%.1f,\"nv12_to_rgb300_us\":%.1f}\n",
		static_cast<unsigned long long>(rx_packets.load()),
		static_cast<unsigned long long>(rx_bytes.load()),
		static_cast<double>(wall_us) / 1000.0,
		static_cast<double>(user_us) / 1000.0,
		static_cast<double>(sys_us) / 1000.0,
		ctx_sw, mb_s, nv12_us_per_frame);
	return 0;
}

#ifndef VISION_HOST_TEST

int xioctl(int fh, unsigned long request, void *arg)
{
	int r;
	do {
		r = ioctl(fh, request, arg);
	} while (r == -1 && errno == EINTR);
	return r;
}

/*
 * Pin current OS thread to specific CPUs while strictly guarding CPU 7
 * (`isolcpus=7` flight-controller core on 8-core A733 per realtime-flight-loop.md).
 */
void pin_current_thread_cpus(const char *role, const int *cpus, size_t count)
{
	long ncpu = sysconf(_SC_NPROCESSORS_ONLN);
	if (ncpu <= 0)
		return;
	cpu_set_t set;
	CPU_ZERO(&set);
	size_t added = 0;
	for (size_t i = 0; i < count; i++) {
		int c = cpus[i];
		if (ncpu >= 8 && c == FLIGHT_ISOLATED_CPU)
			continue; /* Never touch isolated flight-control CPU 7 */
		if (c >= 0 && c < static_cast<int>(ncpu)) {
			CPU_SET(static_cast<size_t>(c), &set);
			added++;
		}
	}
	if (added == 0)
		return;
	if (sched_setaffinity(0, sizeof(set), &set) == 0) {
		std::fprintf(stderr, "AFFINITY: %-10s pinned to cpu", role);
		bool first = true;
		for (size_t i = 0; i < count; i++) {
			int c = cpus[i];
			if (ncpu >= 8 && c == FLIGHT_ISOLATED_CPU)
				continue;
			if (c >= 0 && c < static_cast<int>(ncpu)) {
				std::fprintf(stderr, "%s%d", first ? " " : ",", c);
				first = false;
			}
		}
		std::fprintf(stderr, "\n");
	}
}

constexpr uint64_t ISP_PARAMS_TIMEOUT_US = 500000;

struct sun60i_isp_params_hdr {
	uint32_t version;
	uint32_t module_en_update;
	uint32_t module_ens;
	uint32_t module_cfg_update;
	int16_t blc[4];
	uint16_t wb[4];
	int16_t ccm_coeff[9];
	int16_t ccm_offset[3];
};

void apply_isp_and_sensor(const char *params_dev, const char *sensor_dev,
			  int blc, double r_gain, double g_gain, double b_gain,
			  int exposure_us, double analog_gain, int test_pattern)
{
	if (sensor_dev && sensor_dev[0]) {
		int sfd = open(sensor_dev, O_RDWR);
		if (sfd >= 0) {
			int exp_lines = std::clamp(exposure_us / 15, 16, 3184);
			v4l2_control c{};
			c.id = V4L2_CID_EXPOSURE;
			c.value = exp_lines;
			xioctl(sfd, VIDIOC_S_CTRL, &c);

			if (analog_gain < 1.0)
				analog_gain = 1.0;
			int again = std::clamp(static_cast<int>(512.0 - 512.0 / analog_gain), 0, 448);
			c.id = V4L2_CID_ANALOGUE_GAIN;
			c.value = again;
			xioctl(sfd, VIDIOC_S_CTRL, &c);

			if (test_pattern >= 0) {
				c.id = V4L2_CID_TEST_PATTERN;
				c.value = test_pattern;
				xioctl(sfd, VIDIOC_S_CTRL, &c);
			}
			close(sfd);
		}
	}

	if (!params_dev || !params_dev[0])
		return;

	int pfd = open(params_dev, O_RDWR | O_NONBLOCK);
	if (pfd < 0)
		return;

	v4l2_requestbuffers req{};
	req.count = 1;
	req.type = V4L2_BUF_TYPE_META_OUTPUT;
	req.memory = V4L2_MEMORY_MMAP;
	if (xioctl(pfd, VIDIOC_REQBUFS, &req) < 0) {
		close(pfd);
		return;
	}
	v4l2_buffer b{};
	b.index = 0;
	b.type = V4L2_BUF_TYPE_META_OUTPUT;
	b.memory = V4L2_MEMORY_MMAP;
	if (xioctl(pfd, VIDIOC_QUERYBUF, &b) < 0) {
		close(pfd);
		return;
	}
	void *map = mmap(nullptr, b.length, PROT_READ | PROT_WRITE, MAP_SHARED, pfd, b.m.offset);
	if (map == MAP_FAILED) {
		close(pfd);
		return;
	}
	std::memset(map, 0, b.length);
	auto *h = static_cast<sun60i_isp_params_hdr *>(map);
	h->version = 1;
	h->module_en_update = 7;
	h->module_ens = 7;
	h->module_cfg_update = 7;
	int16_t blc_s = static_cast<int16_t>(-std::abs(blc));
	h->blc[0] = blc_s;
	h->blc[1] = blc_s;
	h->blc[2] = blc_s;
	h->blc[3] = blc_s;
	int wr = std::clamp(static_cast<int>(r_gain * 256.0), 64, 4095);
	int wg = std::clamp(static_cast<int>(g_gain * 256.0), 64, 4095);
	int wb = std::clamp(static_cast<int>(b_gain * 256.0), 64, 4095);
	h->wb[0] = static_cast<uint16_t>(wr);
	h->wb[1] = static_cast<uint16_t>(wg);
	h->wb[2] = static_cast<uint16_t>(wg);
	h->wb[3] = static_cast<uint16_t>(wb);
	static constexpr int16_t ccm[9] = { 380, -85, -39, -60, 365, -49, -20, -115, 391 };
	std::memcpy(h->ccm_coeff, ccm, sizeof(ccm));

	b.bytesused = b.length;
	int mtype = V4L2_BUF_TYPE_META_OUTPUT;
	if (xioctl(pfd, VIDIOC_QBUF, &b) == 0 && xioctl(pfd, VIDIOC_STREAMON, &mtype) == 0) {
		/* The ISP takes the buffer at a frame; do not wait forever if it stalls */
		const uint64_t deadline = monotonic_us() + ISP_PARAMS_TIMEOUT_US;
		int rc;
		while ((rc = xioctl(pfd, VIDIOC_DQBUF, &b)) < 0 && errno == EAGAIN) {
			const uint64_t now = monotonic_us();
			if (now >= deadline) {
				errno = ETIMEDOUT;
				break;
			}
			pollfd p{ pfd, POLLOUT, 0 };
			poll(&p, 1, static_cast<int>((deadline - now) / 1000u) + 1);
		}
		if (rc < 0)
			std::fprintf(stderr, "ERROR: ISP params on %s not applied: %s\n",
				     params_dev, std::strerror(errno));
		xioctl(pfd, VIDIOC_STREAMOFF, &mtype);
	}
	munmap(map, b.length);
	close(pfd);
}

void apply_dw9714_focus(const char *i2c_dev, int focus_pos)
{
	if (!i2c_dev || !i2c_dev[0] || focus_pos < 0)
		return;
	focus_pos = std::min(focus_pos, 1023);
	int fd = open(i2c_dev, O_RDWR);
	if (fd < 0)
		return;
	if (ioctl(fd, I2C_SLAVE_FORCE, 0x0c) == 0 || ioctl(fd, I2C_SLAVE, 0x0c) == 0) {
		uint8_t msg[2] = {
			static_cast<uint8_t>((focus_pos >> 4) & 0x3Fu),
			static_cast<uint8_t>((focus_pos & 0x0Fu) << 4),
		};
		ssize_t wr = write(fd, msg, 2);
		(void)wr;
	}
	close(fd);
}

const char *coco_label(int cid)
{
	static constexpr const char *labels[] = {
		"person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
		"boat", "traffic light", "fire hydrant", "?", "stop sign", "parking meter",
		"bench", "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear",
		"zebra", "giraffe", "?", "backpack", "umbrella", "?", "?", "handbag", "tie",
		"suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite", "baseball bat",
		"baseball glove", "skateboard", "surfboard", "tennis racket", "bottle", "?",
		"wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
		"sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake",
		"chair", "couch", "potted plant", "bed", "?", "dining table", "?", "?", "toilet",
		"?", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave",
		"oven", "toaster", "sink", "refrigerator", "?", "book", "clock", "vase",
		"scissors", "teddy bear", "hair drier", "toothbrush"
	};
	if (cid >= 0 && static_cast<size_t>(cid) < sizeof(labels) / sizeof(labels[0]))
		return labels[cid];
	return "object";
}

struct NpuDetector {
	void *tfl_lib = nullptr;
	void *teflon_lib = nullptr;
	void *model = nullptr;
	void *opts = nullptr;
	void *delegate = nullptr;
	void *interp = nullptr;
	void *(*get_input)(void *, int) = nullptr;
	const void *(*get_output)(const void *, int) = nullptr;
	void *(*tensor_data)(const void *) = nullptr;
	int (*invoke)(void *) = nullptr;
	void (*destroy_delegate)(void *) = nullptr;

	bool init(const char *model_path, bool use_cpu)
	{
		if (!model_path || !model_path[0])
			return false;

		tfl_lib = dlopen("libtensorflow-lite.so", RTLD_LAZY);
		if (!use_cpu)
			teflon_lib = dlopen("/usr/lib/libteflon.so", RTLD_LAZY);
		if (!tfl_lib || (!use_cpu && !teflon_lib)) {
			std::fprintf(stderr, "WARN: TFLite/Teflon dlopen failed (%s)\n", dlerror());
			return false;
		}

		using fn_model_create = void *(*)(const char *);
		using fn_opts_create = void *(*)();
		using fn_opts_threads = void (*)(void *, int);
		using fn_opts_add_del = void (*)(void *, void *);
		using fn_interp_create = void *(*)(void *, void *);
		using fn_alloc = int (*)(void *);
		using fn_create_del = void *(*)(char **, char **, size_t, void (*)(const char *));

		auto model_create = reinterpret_cast<fn_model_create>(dlsym(tfl_lib, "TfLiteModelCreateFromFile"));
		auto opts_create = reinterpret_cast<fn_opts_create>(dlsym(tfl_lib, "TfLiteInterpreterOptionsCreate"));
		auto opts_threads = reinterpret_cast<fn_opts_threads>(dlsym(tfl_lib, "TfLiteInterpreterOptionsSetNumThreads"));
		auto opts_add_del = reinterpret_cast<fn_opts_add_del>(dlsym(tfl_lib, "TfLiteInterpreterOptionsAddDelegate"));
		auto interp_create = reinterpret_cast<fn_interp_create>(dlsym(tfl_lib, "TfLiteInterpreterCreate"));
		auto alloc_tensors = reinterpret_cast<fn_alloc>(dlsym(tfl_lib, "TfLiteInterpreterAllocateTensors"));
		get_input = reinterpret_cast<void *(*)(void *, int)>(dlsym(tfl_lib, "TfLiteInterpreterGetInputTensor"));
		get_output = reinterpret_cast<const void *(*)(const void *, int)>(dlsym(tfl_lib, "TfLiteInterpreterGetOutputTensor"));
		tensor_data = reinterpret_cast<void *(*)(const void *)>(dlsym(tfl_lib, "TfLiteTensorData"));
		invoke = reinterpret_cast<int (*)(void *)>(dlsym(tfl_lib, "TfLiteInterpreterInvoke"));
		auto create_del = teflon_lib
			? reinterpret_cast<fn_create_del>(dlsym(teflon_lib, "tflite_plugin_create_delegate"))
			: nullptr;
		destroy_delegate = teflon_lib
			? reinterpret_cast<void (*)(void *)>(dlsym(teflon_lib, "tflite_plugin_destroy_delegate"))
			: nullptr;

		if (!model_create || !opts_create || !interp_create || !alloc_tensors ||
		    !get_input || !get_output || !tensor_data || !invoke) {
			std::fprintf(stderr, "WARN: TFLite dlsym missing\n");
			return false;
		}

		model = model_create(model_path);
		if (!model) {
			std::fprintf(stderr, "WARN: failed to load model %s\n", model_path);
			return false;
		}
		opts = opts_create();
		if (opts_threads)
			opts_threads(opts, use_cpu ? 2 : 1); /* 2 threads avoids DRAM bus thrash on CPU fallback */
		if (!use_cpu && create_del) {
			delegate = create_del(nullptr, nullptr, 0, nullptr);
			if (delegate && opts_add_del)
				opts_add_del(opts, delegate);
		}
		interp = interp_create(model, opts);
		if (!interp || alloc_tensors(interp) != 0) {
			std::fprintf(stderr, "WARN: TFLite interpreter init failed\n");
			return false;
		}
		std::fprintf(stderr, "SSD-MobileNetV1 loaded (%s): %s\n",
			     use_cpu ? "CPU 2T" : "NPU libteflon.so", model_path);
		return true;
	}
};

/*
 * Zero-copy NV12 CMA dma-buf handoff from CPU 1 Asio reactor to the NPU worker (CPU 2 by default).
 * The worker reads the mmap'd NV12 buffer via LUT+NEON straight into TfLiteTensorData(in_t)
 * (~0.18 ms), immediately posts the CMA buffer release back to CPU 1, and only THEN
 * runs the blocking NPU invoke() (~3.6 - 25.8 ms).
 */
struct NpuFrameJob {
	bool valid = false;
	uint8_t cam_id = 0;
	uint64_t seq = 0;
	uint64_t ts_us = 0;
	int dmabuf_fd = -1;
	const uint8_t *nv12_map = nullptr;
	uint32_t width = 0;
	uint32_t height = 0;
	uint32_t cap_idx = 0;
	void (*release_fn)(void *owner, uint32_t idx) noexcept = nullptr;
	void *release_owner = nullptr;
};

struct NpuWorkerCtx {
	const stream_cfg &cfg;
	asio::io_context &io;
	TxChannel &tx_ch;
	JsonSlotPool &json_pool;
	std::atomic<bool> &stop_flag;

	std::mutex mtx;
	std::condition_variable cv;
	std::atomic<bool> ready{ false };
	std::atomic<bool> busy{ false };
	NpuFrameJob pending{};

	NpuWorkerCtx(const stream_cfg &c, asio::io_context &i, TxChannel &ch,
		     JsonSlotPool &jp, std::atomic<bool> &sf)
		: cfg(c), io(i), tx_ch(ch), json_pool(jp), stop_flag(sf) {}

	bool try_submit(const NpuFrameJob &job)
	{
		if (!ready.load(std::memory_order_acquire) ||
		    busy.load(std::memory_order_relaxed))
			return false;
		std::unique_lock<std::mutex> lk(mtx, std::try_to_lock);
		if (!lk.owns_lock() || pending.valid || busy.load(std::memory_order_relaxed))
			return false;
		pending = job;
		pending.valid = true;
		busy.store(true, std::memory_order_release);
		lk.unlock();
		cv.notify_one();
		return true;
	}

	void wake_stop()
	{
		{
			std::lock_guard<std::mutex> lk(mtx);
			if (pending.valid && pending.release_fn) {
				auto fn = pending.release_fn;
				void *own = pending.release_owner;
				uint32_t idx = pending.cap_idx;
				pending.valid = false;
				pending.release_fn = nullptr;
				asio::post(io, [fn, own, idx]() { fn(own, idx); });
			}
		}
		cv.notify_all();
	}

	void run()
	{
		if (cfg.detect_cpu) {
			/* 2-core sweet spot on A55 cluster avoids bus contention */
			static constexpr int a55_cpu_2[] = { 2, 3 };
			pin_current_thread_cpus("cpu-det", a55_cpu_2, 2);
		} else {
			/* Default A55 CPU 2 leaves both A76 cores (CPU 6 & CPU 7) free */
			const int target_cpu = cfg.npu_cpu;
			pin_current_thread_cpus("npu-det", &target_cpu, 1);
		}

		NpuDetector det;
		if (!det.init(cfg.npu_model, cfg.detect_cpu))
			return;

		Nv12Resizer300 resizer;
		ready.store(true, std::memory_order_release);

		while (!stop_flag.load(std::memory_order_relaxed)) {
			NpuFrameJob job{};
			{
				std::unique_lock<std::mutex> lk(mtx);
				cv.wait(lk, [&]() {
					return pending.valid || stop_flag.load(std::memory_order_relaxed);
				});
				if (!pending.valid && stop_flag.load(std::memory_order_relaxed))
					break;
				job = pending;
				pending.valid = false;
				pending.release_fn = nullptr;
			}

			void *in_t = det.get_input(det.interp, 0);
			auto *in_rgb = static_cast<uint8_t *>(det.tensor_data(in_t));

			/* Cache-sync CMA dma-buf, downsample NV12 -> RGB300 straight into TFLite input, and release CMA buffer immediately! */
			dma_buf_sync sync{};
			sync.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ;
			ioctl(job.dmabuf_fd, DMA_BUF_IOCTL_SYNC, &sync);
			resizer.convert(job.nv12_map, job.width, job.height, in_rgb);
			sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
			ioctl(job.dmabuf_fd, DMA_BUF_IOCTL_SYNC, &sync);

			if (job.release_fn) {
				auto fn = job.release_fn;
				void *own = job.release_owner;
				uint32_t idx = job.cap_idx;
				asio::post(io, [fn, own, idx]() { fn(own, idx); });
			}

			const uint64_t t0 = monotonic_us();
			const int irc = det.invoke(det.interp);
			const double infer_ms = static_cast<double>(monotonic_us() - t0) / 1000.0;
			busy.store(false, std::memory_order_release);
			if (irc != 0)
				continue;

			const auto *boxes = static_cast<const float *>(det.tensor_data(det.get_output(det.interp, 0)));
			const auto *classes = static_cast<const float *>(det.tensor_data(det.get_output(det.interp, 1)));
			const auto *scores = static_cast<const float *>(det.tensor_data(det.get_output(det.interp, 2)));
			const auto *count_f = static_cast<const float *>(det.tensor_data(det.get_output(det.interp, 3)));
			int n = count_f ? std::min(static_cast<int>(*count_f), 10) : 0;

			cubv_detection dets[10];
			size_t ndets = 0;
			for (int i = 0; i < n; i++) {
				if (scores[i] < 0.40f)
					continue;
				int cid = static_cast<int>(classes[i]);
				dets[ndets].y1 = boxes[i * 4 + 0];
				dets[ndets].x1 = boxes[i * 4 + 1];
				dets[ndets].y2 = boxes[i * 4 + 2];
				dets[ndets].x2 = boxes[i * 4 + 3];
				dets[ndets].score = scores[i];
				dets[ndets].class_id = cid;
				dets[ndets].label = coco_label(cid);
				ndets++;
			}

			int slot = json_pool.acquire();
			if (slot >= 0) {
				char *jbuf = reinterpret_cast<char *>(json_pool.bufs[slot].data());
				int off = cubv_format_detections_json(
					jbuf, JSON_SLOT_BYTES, job.cam_id, job.seq, job.ts_us, infer_ms, dets, ndets);
				if (off > 0) {
					TxItem ditem{};
					ditem.msg_type = CUBV_MSG_DETECTIONS;
					ditem.cam_id = job.cam_id;
					ditem.flags = CUBV_FLAG_NONE;
					ditem.seq = job.seq;
					ditem.ts_us = job.ts_us;
					ditem.codec = CUBV_CODEC_JSON;
					ditem.payload_len = static_cast<uint32_t>(off);
					ditem.payload_ptr = json_pool.bufs[slot].data();
					ditem.release_fn = &JsonSlotPool::release_cb;
					ditem.release_owner = &json_pool;
					ditem.release_idx = static_cast<uint32_t>(slot);
					if (!tx_ch.try_send(error_code{}, ditem))
						ditem.release();
				} else {
					json_pool.release(static_cast<uint32_t>(slot));
				}
			}
		}
	}
};

void read_board_cpu_temp(uint64_t *prev_total, uint64_t *prev_idle,
			 double *cpu_pct, double *temp_c)
{
	*cpu_pct = 0.0;
	*temp_c = 0.0;
	if (FILE *f = std::fopen("/proc/stat", "r")) {
		unsigned long long u = 0, n = 0, s = 0, id = 0, io = 0, irq = 0, sirq = 0;
		if (std::fscanf(f, "cpu %llu %llu %llu %llu %llu %llu %llu",
				&u, &n, &s, &id, &io, &irq, &sirq) >= 4) {
			uint64_t idle = id + io;
			uint64_t total = u + n + s + idle + irq + sirq;
			if (*prev_total > 0 && total > *prev_total) {
				uint64_t dt = total - *prev_total;
				uint64_t di = idle - *prev_idle;
				*cpu_pct = 100.0 * static_cast<double>(dt - di) / static_cast<double>(dt);
			}
			*prev_total = total;
			*prev_idle = idle;
		}
		std::fclose(f);
	}
	if (FILE *f = std::fopen("/sys/class/thermal/thermal_zone0/temp", "r")) {
		long mc = 0;
		if (std::fscanf(f, "%ld", &mc) == 1)
			*temp_c = static_cast<double>(mc) / 1000.0;
		std::fclose(f);
	}
}

/* ---- Single-camera non-blocking V4L2 + Cedrus C++20 coroutine state ---- */

struct CamPipeline {
	static constexpr int NUM_CAP_BUFS = 6;
	static constexpr int NUM_ENC_BUFS = 8;

	asio::io_context &io;
	const stream_cfg &cfg;
	const char *cap_dev;
	IspWorker &isp;
	size_t isp_slot;
	uint8_t cam_id;
	NpuWorkerCtx *npu;
	TxChannel &tx_ch;
	std::atomic<bool> &stop_flag;
	std::atomic<uint64_t> &dropped_video;

	asio::posix::stream_descriptor *cap_wait = nullptr;
	asio::posix::stream_descriptor *enc_wait = nullptr;
	int cap_fd = -1;
	int enc_fd = -1;
	bool streaming = false;
	size_t nv12_size = 0;
	size_t buf_size = 0;

	std::array<int, NUM_CAP_BUFS> buf_fds{};
	std::array<uint8_t *, NUM_CAP_BUFS> buf_maps{};
	std::array<int, NUM_CAP_BUFS> cap_refcnt{};

	struct EncBuf {
		void *start = nullptr;
		size_t length = 0;
	};
	std::array<EncBuf, NUM_ENC_BUFS> enc_cap_bufs{};
	int enc_inflight_tx = 0;

	CamPipeline(asio::io_context &ctx, const stream_cfg &c, const char *cdev,
		    IspWorker &iw, size_t slot, uint8_t cid, NpuWorkerCtx *n,
		    TxChannel &ch, std::atomic<bool> &sf, std::atomic<uint64_t> &dv)
		: io(ctx), cfg(c), cap_dev(cdev), isp(iw),
		  isp_slot(slot), cam_id(cid), npu(n), tx_ch(ch),
		  stop_flag(sf), dropped_video(dv)
	{
		buf_fds.fill(-1);
		buf_maps.fill(nullptr);
		cap_refcnt.fill(0);
	}

	~CamPipeline() { teardown(); }

	/* Wake run() from a V4L2 wait; it sees the error and returns */
	void cancel_waits()
	{
		error_code ig;
		if (cap_wait)
			cap_wait->cancel(ig);
		if (enc_wait)
			enc_wait->cancel(ig);
	}

	void release_cap_buf(uint32_t idx) noexcept
	{
		if (idx >= NUM_CAP_BUFS)
			return;
		if (--cap_refcnt[idx] > 0)
			return;
		if (!streaming || stop_flag.load(std::memory_order_relaxed) || cap_fd < 0)
			return;
		v4l2_buffer b{};
		b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		b.memory = V4L2_MEMORY_DMABUF;
		b.index = idx;
		b.m.fd = buf_fds[idx];
		b.length = static_cast<uint32_t>(buf_size);
		xioctl(cap_fd, VIDIOC_QBUF, &b);
	}

	void release_raw_tx_cap_buf(uint32_t idx) noexcept
	{
		if (idx < NUM_CAP_BUFS && buf_fds[idx] >= 0) {
			dma_buf_sync sync{};
			sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
			ioctl(buf_fds[idx], DMA_BUF_IOCTL_SYNC, &sync);
		}
		release_cap_buf(idx);
	}

	void release_enc_cap_buf(uint32_t idx) noexcept
	{
		if (idx >= NUM_ENC_BUFS)
			return;
		if (enc_inflight_tx > 0)
			enc_inflight_tx--;
		if (!streaming || stop_flag.load(std::memory_order_relaxed) || enc_fd < 0)
			return;
		v4l2_buffer b{};
		b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		b.memory = V4L2_MEMORY_MMAP;
		b.index = idx;
		xioctl(enc_fd, VIDIOC_QBUF, &b);
	}

	static void release_cap_cb(void *owner, uint32_t idx) noexcept
	{
		static_cast<CamPipeline *>(owner)->release_cap_buf(idx);
	}

	static void release_raw_tx_cb(void *owner, uint32_t idx) noexcept
	{
		static_cast<CamPipeline *>(owner)->release_raw_tx_cap_buf(idx);
	}

	static void release_enc_cb(void *owner, uint32_t idx) noexcept
	{
		static_cast<CamPipeline *>(owner)->release_enc_cap_buf(idx);
	}

	void teardown() noexcept
	{
		streaming = false;
		if (cap_fd >= 0) {
			int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			xioctl(cap_fd, VIDIOC_STREAMOFF, &type);
		}
		if (enc_fd >= 0) {
			int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			xioctl(enc_fd, VIDIOC_STREAMOFF, &type);
			type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
			xioctl(enc_fd, VIDIOC_STREAMOFF, &type);
			for (int i = 0; i < NUM_ENC_BUFS; i++) {
				if (enc_cap_bufs[i].start && enc_cap_bufs[i].start != MAP_FAILED) {
					munmap(enc_cap_bufs[i].start, enc_cap_bufs[i].length);
					enc_cap_bufs[i].start = nullptr;
				}
			}
			close(enc_fd);
			enc_fd = -1;
		}
		for (int i = 0; i < NUM_CAP_BUFS; i++) {
			if (buf_maps[i] && buf_maps[i] != MAP_FAILED) {
				munmap(buf_maps[i], buf_size);
				buf_maps[i] = nullptr;
			}
			if (buf_fds[i] >= 0) {
				close(buf_fds[i]);
				buf_fds[i] = -1;
			}
		}
		if (cap_fd >= 0) {
			close(cap_fd);
			cap_fd = -1;
		}
	}

	asio::awaitable<void> run()
	{
		const bool is_raw_nv12 = std::strcmp(cfg.codec_name, "nv12") == 0;
		const bool is_hevc = std::strcmp(cfg.codec_name, "h265") == 0;
		const uint32_t v4l2_codec = is_hevc ? V4L2_PIX_FMT_HEVC : V4L2_PIX_FMT_H264;
		const uint32_t cubv_codec = is_raw_nv12
			? CUBV_CODEC_NV12_RAW
			: (is_hevc ? CUBV_CODEC_H265_ANNEXB : CUBV_CODEC_H264_ANNEXB);

		cap_fd = open(cap_dev, O_RDWR | O_NONBLOCK);
		if (cap_fd < 0) {
			std::fprintf(stderr, "ERROR: open capture %s failed: %s\n",
				     cap_dev, std::strerror(errno));
			stop_flag.store(true);
			co_return;
		}

		if (!is_raw_nv12) {
			enc_fd = open(cfg.enc_dev, O_RDWR | O_NONBLOCK);
			if (enc_fd < 0) {
				std::fprintf(stderr, "ERROR: open encoder %s failed: %s\n",
					     cfg.enc_dev, std::strerror(errno));
				stop_flag.store(true);
				co_return;
			}
		}

		int heap_fd = open("/dev/dma_heap/default_cma_region", O_RDWR);
		if (heap_fd < 0) {
			std::perror("open default_cma_region");
			stop_flag.store(true);
			co_return;
		}

		nv12_size = static_cast<size_t>(cfg.width) * cfg.height * 3u / 2u;
		buf_size = (nv12_size + 4095u) & ~static_cast<size_t>(4095u);

		for (int i = 0; i < NUM_CAP_BUFS; i++) {
			dma_heap_allocation_data alloc{};
			alloc.len = buf_size;
			alloc.fd_flags = O_RDWR | O_CLOEXEC;
			if (xioctl(heap_fd, DMA_HEAP_IOCTL_ALLOC, &alloc) < 0) {
				std::perror("DMA_HEAP_IOCTL_ALLOC");
				close(heap_fd);
				stop_flag.store(true);
				co_return;
			}
			buf_fds[i] = static_cast<int>(alloc.fd);
			buf_maps[i] = static_cast<uint8_t *>(
				mmap(nullptr, buf_size, PROT_READ, MAP_SHARED, buf_fds[i], 0));
		}
		close(heap_fd);

		v4l2_format cap_fmt{};
		cap_fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		cap_fmt.fmt.pix.width = cfg.width;
		cap_fmt.fmt.pix.height = cfg.height;
		cap_fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_NV12;
		cap_fmt.fmt.pix.field = V4L2_FIELD_NONE;
		if (xioctl(cap_fd, VIDIOC_S_FMT, &cap_fmt) < 0) {
			std::perror("capture VIDIOC_S_FMT");
			stop_flag.store(true);
			co_return;
		}

		v4l2_requestbuffers cap_req{};
		cap_req.count = NUM_CAP_BUFS;
		cap_req.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		cap_req.memory = V4L2_MEMORY_DMABUF;
		if (xioctl(cap_fd, VIDIOC_REQBUFS, &cap_req) < 0) {
			std::perror("capture VIDIOC_REQBUFS");
			stop_flag.store(true);
			co_return;
		}

		if (!is_raw_nv12) {
			v4l2_format enc_out_fmt{};
			enc_out_fmt.type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
			enc_out_fmt.fmt.pix.width = cfg.width;
			enc_out_fmt.fmt.pix.height = cfg.height;
			enc_out_fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_NV12;
			enc_out_fmt.fmt.pix.field = V4L2_FIELD_NONE;

			v4l2_format enc_cap_fmt{};
			enc_cap_fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			enc_cap_fmt.fmt.pix.pixelformat = v4l2_codec;

			if (xioctl(enc_fd, VIDIOC_S_FMT, &enc_out_fmt) < 0 ||
			    xioctl(enc_fd, VIDIOC_S_FMT, &enc_cap_fmt) < 0) {
				std::perror("encoder VIDIOC_S_FMT");
				stop_flag.store(true);
				co_return;
			}

			v4l2_control ctrl{};
			ctrl.id = V4L2_CID_MPEG_VIDEO_BITRATE;
			ctrl.value = static_cast<int32_t>(cfg.bitrate_kbps * 1000u);
			xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);
			ctrl.id = V4L2_CID_MPEG_VIDEO_GOP_SIZE;
			ctrl.value = static_cast<int32_t>(cfg.gop);
			xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);

			const int qp = (cfg.qp >= 10 && cfg.qp <= 45) ? cfg.qp : 18;
			const struct { uint32_t id; int32_t val; } enc_ctrls[] = {
				{ V4L2_CID_MPEG_VIDEO_H264_I_FRAME_QP, qp },
				{ V4L2_CID_MPEG_VIDEO_H264_P_FRAME_QP, qp + 2 },
				{ V4L2_CID_MPEG_VIDEO_H264_CHROMA_QP_INDEX_OFFSET, 0 },
				{ V4L2_CID_MPEG_VIDEO_H264_ENTROPY_MODE, V4L2_MPEG_VIDEO_H264_ENTROPY_MODE_CABAC },
				{ V4L2_CID_MPEG_VIDEO_HEVC_I_FRAME_QP, qp },
				{ V4L2_CID_MPEG_VIDEO_HEVC_P_FRAME_QP, qp + 2 },
				{ V4L2_CID_MPEG_VIDEO_PREPEND_SPSPPS_TO_IDR, 1 },
			};
			for (const auto &ec : enc_ctrls) {
				ctrl.id = ec.id;
				ctrl.value = ec.val;
				xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);
			}

			v4l2_requestbuffers eo{};
			eo.count = NUM_CAP_BUFS;
			eo.type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
			eo.memory = V4L2_MEMORY_DMABUF;

			v4l2_requestbuffers ec{};
			ec.count = NUM_ENC_BUFS;
			ec.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			ec.memory = V4L2_MEMORY_MMAP;

			if (xioctl(enc_fd, VIDIOC_REQBUFS, &eo) < 0 ||
			    xioctl(enc_fd, VIDIOC_REQBUFS, &ec) < 0) {
				std::perror("encoder VIDIOC_REQBUFS");
				stop_flag.store(true);
				co_return;
			}

			for (int i = 0; i < NUM_ENC_BUFS; i++) {
				v4l2_buffer b{};
				b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
				b.memory = V4L2_MEMORY_MMAP;
				b.index = static_cast<uint32_t>(i);
				if (xioctl(enc_fd, VIDIOC_QUERYBUF, &b) < 0) {
					stop_flag.store(true);
					co_return;
				}
				enc_cap_bufs[i].length = b.length;
				enc_cap_bufs[i].start = mmap(
					nullptr, b.length, PROT_READ, MAP_SHARED, enc_fd, b.m.offset);
				if (enc_cap_bufs[i].start == MAP_FAILED ||
				    xioctl(enc_fd, VIDIOC_QBUF, &b) < 0) {
					stop_flag.store(true);
					co_return;
				}
			}
		}

		for (int i = 0; i < NUM_CAP_BUFS; i++) {
			v4l2_buffer b{};
			b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			b.memory = V4L2_MEMORY_DMABUF;
			b.index = static_cast<uint32_t>(i);
			b.m.fd = buf_fds[i];
			b.length = static_cast<uint32_t>(buf_size);
			if (xioctl(cap_fd, VIDIOC_QBUF, &b) < 0) {
				stop_flag.store(true);
				co_return;
			}
		}

		int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		if (xioctl(cap_fd, VIDIOC_STREAMON, &type) < 0) {
			std::perror("capture STREAMON");
			stop_flag.store(true);
			co_return;
		}
		if (!is_raw_nv12) {
			type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
			if (xioctl(enc_fd, VIDIOC_STREAMON, &type) < 0) {
				stop_flag.store(true);
				co_return;
			}
			type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			if (xioctl(enc_fd, VIDIOC_STREAMON, &type) < 0) {
				stop_flag.store(true);
				co_return;
			}
		}
		streaming = true;

		/* Wrap V4L2 fds in Boost.Asio epoll descriptors AFTER STREAMON */
		asio::posix::stream_descriptor cap_desc(io, cap_fd);
		std::unique_ptr<asio::posix::stream_descriptor> enc_desc;
		if (!is_raw_nv12)
			enc_desc = std::make_unique<asio::posix::stream_descriptor>(io, enc_fd);

		cap_wait = &cap_desc;
		enc_wait = enc_desc.get();
		struct DescReleaser {
			CamPipeline &cam;
			~DescReleaser()
			{
				(void)cam.cap_wait->release();
				if (cam.enc_wait)
					(void)cam.enc_wait->release();
				cam.cap_wait = nullptr;
				cam.enc_wait = nullptr;
			}
		} desc_guard{ *this };

		isp.camera_started(isp_slot);

		for (uint64_t seq = 0;
		     !stop_flag.load(std::memory_order_relaxed) &&
		     (cfg.max_frames <= 0 || seq < static_cast<uint64_t>(cfg.max_frames));
		     seq++) {
			v4l2_buffer cap_b{};
			cap_b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
			cap_b.memory = V4L2_MEMORY_DMABUF;
			while (xioctl(cap_fd, VIDIOC_DQBUF, &cap_b) < 0) {
				if (errno != EAGAIN) {
					stop_flag.store(true);
					break;
				}
				auto [ec] = co_await cap_desc.async_wait(
					asio::posix::stream_descriptor::wait_read,
					asio::as_tuple(asio::use_awaitable));
				if (ec || stop_flag.load(std::memory_order_relaxed)) {
					stop_flag.store(true);
					break;
				}
			}
			if (stop_flag.load(std::memory_order_relaxed))
				break;

			const uint32_t cidx = cap_b.index;
			cap_refcnt[cidx] = 1; /* Held by coroutine frame */
			const uint64_t ts_us = monotonic_us();

			/* Zero-copy handoff to the NPU worker if idle */
			if (npu && buf_maps[cidx] != MAP_FAILED) {
				NpuFrameJob job{};
				job.cam_id = cam_id;
				job.seq = seq;
				job.ts_us = ts_us;
				job.dmabuf_fd = buf_fds[cidx];
				job.nv12_map = buf_maps[cidx];
				job.width = cfg.width;
				job.height = cfg.height;
				job.cap_idx = cidx;
				job.release_fn = &CamPipeline::release_cap_cb;
				job.release_owner = this;
				cap_refcnt[cidx]++;
				if (!npu->try_submit(job))
					cap_refcnt[cidx]--;
			}

			if (is_raw_nv12) {
				dma_buf_sync sync{};
				sync.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ;
				ioctl(buf_fds[cidx], DMA_BUF_IOCTL_SYNC, &sync);

				cap_refcnt[cidx]++;
				TxItem item{};
				item.msg_type = CUBV_MSG_VIDEO_FRAME;
				item.cam_id = cam_id;
				item.flags = CUBV_FLAG_KEYFRAME;
				item.seq = seq;
				item.ts_us = ts_us;
				item.codec = cubv_codec;
				item.payload_len = static_cast<uint32_t>(nv12_size);
				item.payload_ptr = buf_maps[cidx];
				item.release_fn = &CamPipeline::release_raw_tx_cb;
				item.release_owner = this;
				item.release_idx = cidx;

				auto [sec] = co_await tx_ch.async_send(
					error_code{}, item, asio::as_tuple(asio::use_awaitable));
				if (sec) {
					item.release();
					release_cap_buf(cidx);
					stop_flag.store(true);
					break;
				}
				release_cap_buf(cidx);
			} else {
				v4l2_buffer enc_out_b{};
				enc_out_b.type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
				enc_out_b.memory = V4L2_MEMORY_DMABUF;
				enc_out_b.index = cidx;
				enc_out_b.m.fd = buf_fds[cidx];
				enc_out_b.length = static_cast<uint32_t>(buf_size);
				enc_out_b.bytesused = static_cast<uint32_t>(nv12_size);
				enc_out_b.timestamp = cap_b.timestamp;

				if (xioctl(enc_fd, VIDIOC_QBUF, &enc_out_b) < 0) {
					release_cap_buf(cidx);
					stop_flag.store(true);
					break;
				}
				cap_refcnt[cidx]++; /* Held by Cedrus OUTPUT */

				v4l2_buffer enc_cap_b{};
				enc_cap_b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
				enc_cap_b.memory = V4L2_MEMORY_MMAP;
				while (xioctl(enc_fd, VIDIOC_DQBUF, &enc_cap_b) < 0) {
					if (errno != EAGAIN) {
						stop_flag.store(true);
						break;
					}
					auto [ec] = co_await enc_desc->async_wait(
						asio::posix::stream_descriptor::wait_read,
						asio::as_tuple(asio::use_awaitable));
					if (ec || stop_flag.load(std::memory_order_relaxed)) {
						stop_flag.store(true);
						break;
					}
				}
				if (stop_flag.load(std::memory_order_relaxed)) {
					release_cap_buf(cidx);
					break;
				}

				/* Reclaim Cedrus OUTPUT dma-buf as soon as M2M job finished */
				v4l2_buffer done_out{};
				done_out.type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
				done_out.memory = V4L2_MEMORY_DMABUF;
				while (xioctl(enc_fd, VIDIOC_DQBUF, &done_out) < 0) {
					if (errno != EAGAIN) {
						stop_flag.store(true);
						break;
					}
					auto [ec] = co_await enc_desc->async_wait(
						asio::posix::stream_descriptor::wait_write,
						asio::as_tuple(asio::use_awaitable));
					if (ec || stop_flag.load(std::memory_order_relaxed)) {
						stop_flag.store(true);
						break;
					}
				}
				release_cap_buf(done_out.index); /* Cedrus OUTPUT done */
				release_cap_buf(cidx);           /* Coroutine frame done */

				if (stop_flag.load(std::memory_order_relaxed))
					break;

				const uint32_t eidx = enc_cap_b.index;
				const uint8_t flags = (enc_cap_b.flags & V4L2_BUF_FLAG_KEYFRAME)
					? CUBV_FLAG_KEYFRAME
					: CUBV_FLAG_NONE;
				const bool can_drop = !(flags & CUBV_FLAG_KEYFRAME);

				/* Keep at least 2 CAPTURE buffers queued in Cedrus during Wi-Fi stalls */
				if (can_drop && enc_inflight_tx >= (NUM_ENC_BUFS - 2)) {
					dropped_video.fetch_add(1u, std::memory_order_relaxed);
					xioctl(enc_fd, VIDIOC_QBUF, &enc_cap_b);
					continue;
				}

				enc_inflight_tx++;
				TxItem item{};
				item.msg_type = CUBV_MSG_VIDEO_FRAME;
				item.cam_id = cam_id;
				item.flags = flags;
				item.seq = seq;
				item.ts_us = ts_us;
				item.codec = cubv_codec;
				item.payload_len = enc_cap_b.bytesused;
				item.payload_ptr = static_cast<const uint8_t *>(enc_cap_bufs[eidx].start);
				item.release_fn = &CamPipeline::release_enc_cb;
				item.release_owner = this;
				item.release_idx = eidx;

				if (can_drop) {
					if (!tx_ch.try_send(error_code{}, item)) {
						dropped_video.fetch_add(1u, std::memory_order_relaxed);
						item.release();
					}
				} else {
					auto [sec] = co_await tx_ch.async_send(
						error_code{}, item, asio::as_tuple(asio::use_awaitable));
					if (sec) {
						item.release();
						stop_flag.store(true);
						break;
					}
				}
			}
		}

		stop_flag.store(true);
	}
};

int run_board_stream(const stream_cfg &cfg)
{
	const bool is_raw_nv12 = std::strcmp(cfg.codec_name, "nv12") == 0;
	const bool is_dual = (cfg.cap_dev2 && cfg.cap_dev2[0]);
	const bool has_npu = (cfg.npu_model && cfg.npu_model[0]);

	/* Single Boost.Asio epoll reactor pinned to A55 CPU 1 */
	static constexpr int a55_reactor[] = { 1 };
	pin_current_thread_cpus("asio-io", a55_reactor, 1);

	asio::io_context io{ 1 };
	tcp::acceptor acc(io, tcp::endpoint(tcp::v4(), cfg.port));
	acc.set_option(tcp::acceptor::reuse_address(true));

	std::printf("LISTENING %u\n", cfg.port);
	std::fflush(stdout);

	tcp::socket sock(io);
	error_code aec;
	acc.accept(sock, aec);
	if (aec) {
		std::fprintf(stderr, "accept failed: %s\n", aec.message().c_str());
		return 1;
	}
	sock.set_option(tcp::no_delay(true));
	sock.set_option(asio::socket_base::send_buffer_size(512 * 1024));

	char hello_json[768];
	int hn = cubv_format_hello_json(
		hello_json, sizeof(hello_json), CUBV_FLAG_NONE,
		is_raw_nv12 ? "v4l2-raw-asio" : "v4l2-cedrus-asio", cfg);
	if (hn < 0 ||
	    cubv_send_packet_fd(sock.native_handle(), CUBV_MSG_HELLO, CUBV_GLOBAL_CAM,
				CUBV_FLAG_NONE, 0, monotonic_us(),
				CUBV_CODEC_JSON, hello_json, static_cast<uint32_t>(hn)) < 0) {
		std::perror("cubv_send_hello");
		return 1;
	}

	std::atomic<bool> stop_flag{ false };
	std::atomic<uint64_t> dropped_video{ 0 };
	TxChannel tx_ch{ io, TX_QUEUE_CAP };
	JsonSlotPool json_pool;
	StreamSession session{ io, sock, tx_ch, stop_flag };
	IspWorker isp([&cfg](size_t cam, const IspRequest &q) {
		apply_isp_and_sensor(cam ? cfg.isp_params_dev2 : cfg.isp_params_dev,
				     cam ? cfg.sensor_subdev2 : cfg.sensor_subdev,
				     q.blc, q.r_gain, q.g_gain, q.b_gain,
				     q.exposure_us, q.analog_gain, q.test_pattern);
		if (q.focus >= 0)
			apply_dw9714_focus(cam ? cfg.vcm_i2c2 : cfg.vcm_i2c, q.focus);
	});

	std::unique_ptr<NpuWorkerCtx> npu_ctx;
	std::thread npu_thread;
	if (has_npu) {
		npu_ctx = std::make_unique<NpuWorkerCtx>(cfg, io, tx_ch, json_pool, stop_flag);
		npu_thread = std::thread([&]() { npu_ctx->run(); });
	}

	CamPipeline cam0(io, cfg, cfg.cap_dev, isp, 0,
			 is_dual ? 0 : cfg.cam_id, npu_ctx.get(), tx_ch, stop_flag, dropped_video);
	std::unique_ptr<CamPipeline> cam1;
	if (is_dual) {
		cam1 = std::make_unique<CamPipeline>(
			io, cfg, cfg.cap_dev2, isp, 1,
			1, nullptr, tx_ch, stop_flag, dropped_video);
	}

	/* 1. Serialized non-blocking scatter-gather TCP writer coroutine */
	asio::co_spawn(
		io,
		[&]() -> asio::awaitable<void> {
			co_await tx_writer_coro(sock, tx_ch);
			session.writer_finished();
		},
		asio::detached);

	/* 2. Camera V4L2 + Cedrus M2M coroutines */
	session.cancel_cameras = [&]() {
		cam0.cancel_waits();
		if (cam1)
			cam1->cancel_waits();
	};
	auto run_camera = [&](CamPipeline &cam) -> asio::awaitable<void> {
		co_await cam.run();
		session.begin_stop();
	};
	asio::co_spawn(io, run_camera(cam0), asio::detached);
	if (cam1)
		asio::co_spawn(io, run_camera(*cam1), asio::detached);

	/* 3. Event-driven ISP_PARAMS control RX coroutine; IspWorker does the blocking ioctls */
	asio::co_spawn(
		io,
		[&]() -> asio::awaitable<void> {
			std::vector<char> rx_buf;
			while (!stop_flag.load(std::memory_order_relaxed)) {
				uint8_t raw[32];
				auto [ec, n] = co_await asio::async_read(
					sock, asio::buffer(raw, sizeof(raw)),
					asio::as_tuple(asio::use_awaitable));
				(void)n;
				if (ec)
					break;
				cubv_header hdr{};
				if (cubv_decode_header(raw, hdr) < 0 || hdr.payload_len > 65536u)
					break;
				rx_buf.resize(hdr.payload_len + 1u);
				if (hdr.payload_len > 0) {
					auto [pec, pn] = co_await asio::async_read(
						sock, asio::buffer(rx_buf.data(), hdr.payload_len),
						asio::as_tuple(asio::use_awaitable));
					(void)pn;
					if (pec)
						break;
				}
				rx_buf[hdr.payload_len] = '\0';
				if (hdr.msg_type == CUBV_MSG_ISP_PARAMS) {
					double blc = 264.0, rg = 1.05, gg = 1.0, bg = 2.65;
					double exp_us = 36000.0, again = 10.0, focus = -1.0, tp = -1.0;
					json_get_double(rx_buf.data(), "blc", &blc);
					json_get_double(rx_buf.data(), "r_gain", &rg);
					json_get_double(rx_buf.data(), "g_gain", &gg);
					json_get_double(rx_buf.data(), "b_gain", &bg);
					json_get_double(rx_buf.data(), "exposure_us", &exp_us);
					json_get_double(rx_buf.data(), "analog_gain", &again);
					json_get_double(rx_buf.data(), "focus", &focus);
					json_get_double(rx_buf.data(), "test_pattern", &tp);
					std::fprintf(
						stderr,
						"ISP_PARAMS: blc=%d rg=%.2f gg=%.2f bg=%.2f exp=%d again=%.2f focus=%d tp=%d\n",
						static_cast<int>(blc), rg, gg, bg,
						static_cast<int>(exp_us), again,
						static_cast<int>(focus), static_cast<int>(tp));
					IspRequest req{};
					req.blc = static_cast<int>(blc);
					req.r_gain = rg;
					req.g_gain = gg;
					req.b_gain = bg;
					req.exposure_us = static_cast<int>(exp_us);
					req.analog_gain = again;
					req.test_pattern = static_cast<int>(tp);
					req.focus = static_cast<int>(focus);
					isp.submit(0, req);
					if (is_dual)
						isp.submit(1, req);
				}
			}
		},
		asio::detached);

	/* 4. 1 Hz board telemetry coroutine */
	asio::co_spawn(
		io,
		[&]() -> asio::awaitable<void> {
			uint64_t prev_total = 0, prev_idle = 0, stat_seq = 0;
			while (!stop_flag.load(std::memory_order_relaxed)) {
				session.stats_timer.expires_after(std::chrono::seconds(1));
				auto [ec] = co_await session.stats_timer.async_wait(asio::as_tuple(asio::use_awaitable));
				if (ec || stop_flag.load(std::memory_order_relaxed))
					break;
				double cpu_pct = 0.0, temp_c = 0.0;
				read_board_cpu_temp(&prev_total, &prev_idle, &cpu_pct, &temp_c);
				int slot = json_pool.acquire();
				if (slot >= 0) {
					char *sjson = reinterpret_cast<char *>(json_pool.bufs[slot].data());
					int sn = std::snprintf(
						sjson, JSON_SLOT_BYTES,
						"{\"cpu_pct\":%.1f,\"temp_c\":%.1f,\"codec\":\"%s\","
						"\"qp\":%d,\"dropped_video\":%llu}",
						cpu_pct, temp_c, cfg.codec_name, cfg.qp,
						static_cast<unsigned long long>(
							dropped_video.load(std::memory_order_relaxed)));
					if (sn > 0) {
						TxItem st{};
						st.msg_type = CUBV_MSG_STATS;
						st.cam_id = is_dual ? 0 : cfg.cam_id;
						st.flags = CUBV_FLAG_NONE;
						st.seq = stat_seq++;
						st.ts_us = monotonic_us();
						st.codec = CUBV_CODEC_JSON;
						st.payload_len = static_cast<uint32_t>(sn);
						st.payload_ptr = json_pool.bufs[slot].data();
						st.release_fn = &JsonSlotPool::release_cb;
						st.release_owner = &json_pool;
						st.release_idx = static_cast<uint32_t>(slot);
						if (!tx_ch.try_send(error_code{}, st))
							st.release();
					} else {
						json_pool.release(static_cast<uint32_t>(slot));
					}
				}
			}
		},
		asio::detached);

	io.run();

	if (npu_ctx)
		npu_ctx->wake_stop();
	if (npu_thread.joinable())
		npu_thread.join();

	error_code ig;
	sock.close(ig);
	acc.close(ig);
	return 0;
}

#endif /* !VISION_HOST_TEST */

void usage(const char *prog)
{
	std::fprintf(
		stderr,
		"Usage:\n"
		"  %s --selftest [OUT_FILE|-]\n"
		"  %s --selftest-nv12\n"
		"  %s --bench-local [FRAMES]\n"
		"  %s --mock-serve [--port 0] [--max-frames 30] [--device2 mock] [--mock-isp-stall-ms 0]\n"
		"  %s --board a7z|a7a|a5e --codec h264|h265|nv12 --device /dev/video0 --enc /dev/video6\n"
		"     [--cam-id 0] [--name CSI-R] [--port 5555] [--width 1920 --height 1080 --fps 30]\n"
		"     [--bitrate-kbps 2000] [--gop 30] [--qp 18] [--max-frames 0]\n",
		prog, prog, prog, prog, prog);
}

} // namespace

int main(int argc, char **argv)
{
	const char *selftest_out = nullptr;
	bool do_selftest = false;
	bool do_bench_local = false;
	int bench_frames = 2000;
	bool do_mock_serve = false;
	stream_cfg cfg{};

	for (int i = 1; i < argc; i++) {
		if (std::strcmp(argv[i], "--selftest") == 0) {
			do_selftest = true;
			if (i + 1 < argc && argv[i + 1][0] != '-')
				selftest_out = argv[++i];
		} else if (std::strcmp(argv[i], "--selftest-nv12") == 0) {
			return run_selftest_nv12();
		} else if (std::strcmp(argv[i], "--mock-isp-stall-ms") == 0 && i + 1 < argc) {
			cfg.mock_isp_stall_ms = std::atoi(argv[++i]);
		} else if (std::strcmp(argv[i], "--bench-local") == 0) {
			do_bench_local = true;
			if (i + 1 < argc && argv[i + 1][0] != '-')
				bench_frames = std::atoi(argv[++i]);
		} else if (std::strcmp(argv[i], "--mock-serve") == 0) {
			do_mock_serve = true;
		} else if (std::strcmp(argv[i], "--board") == 0 && i + 1 < argc) {
			cfg.board = argv[++i];
			if (std::strcmp(cfg.board, "a5e") == 0) {
				cfg.bitrate_kbps = 1000;
				cfg.cam_name = "CSI-0";
				cfg.position = "center";
			} else if (std::strcmp(cfg.board, "a7a") == 0) {
				cfg.cam_name = "CSI-0";
				cfg.position = "center";
			}
		} else if (std::strcmp(argv[i], "--codec") == 0 && i + 1 < argc) {
			cfg.codec_name = argv[++i];
		} else if (std::strcmp(argv[i], "--name") == 0 && i + 1 < argc) {
			cfg.cam_name = argv[++i];
		} else if (std::strcmp(argv[i], "--cam-id") == 0 && i + 1 < argc) {
			cfg.cam_id = static_cast<uint8_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--device") == 0 && i + 1 < argc) {
			cfg.cap_dev = argv[++i];
		} else if (std::strcmp(argv[i], "--device2") == 0 && i + 1 < argc) {
			cfg.cap_dev2 = argv[++i];
		} else if (std::strcmp(argv[i], "--enc") == 0 && i + 1 < argc) {
			cfg.enc_dev = argv[++i];
		} else if (std::strcmp(argv[i], "--isp-params") == 0 && i + 1 < argc) {
			cfg.isp_params_dev = argv[++i];
		} else if (std::strcmp(argv[i], "--isp-params2") == 0 && i + 1 < argc) {
			cfg.isp_params_dev2 = argv[++i];
		} else if (std::strcmp(argv[i], "--sensor-subdev") == 0 && i + 1 < argc) {
			cfg.sensor_subdev = argv[++i];
		} else if (std::strcmp(argv[i], "--sensor-subdev2") == 0 && i + 1 < argc) {
			cfg.sensor_subdev2 = argv[++i];
		} else if (std::strcmp(argv[i], "--vcm-i2c") == 0 && i + 1 < argc) {
			cfg.vcm_i2c = argv[++i];
		} else if (std::strcmp(argv[i], "--vcm-i2c2") == 0 && i + 1 < argc) {
			cfg.vcm_i2c2 = argv[++i];
		} else if (std::strcmp(argv[i], "--npu-model") == 0 && i + 1 < argc) {
			cfg.npu_model = argv[++i];
		} else if (std::strcmp(argv[i], "--detect-cpu") == 0) {
			cfg.detect_cpu = true;
		} else if (std::strcmp(argv[i], "--npu-cpu") == 0 && i + 1 < argc) {
			cfg.npu_cpu = std::atoi(argv[++i]);
		} else if (std::strcmp(argv[i], "--qp") == 0 && i + 1 < argc) {
			cfg.qp = std::atoi(argv[++i]);
		} else if (std::strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
			cfg.port = static_cast<uint16_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--width") == 0 && i + 1 < argc) {
			cfg.width = static_cast<uint32_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--height") == 0 && i + 1 < argc) {
			cfg.height = static_cast<uint32_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--fps") == 0 && i + 1 < argc) {
			cfg.fps = static_cast<uint32_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--bitrate-kbps") == 0 && i + 1 < argc) {
			cfg.bitrate_kbps = static_cast<uint32_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--gop") == 0 && i + 1 < argc) {
			cfg.gop = static_cast<uint32_t>(std::atoi(argv[++i]));
		} else if (std::strcmp(argv[i], "--max-frames") == 0 && i + 1 < argc) {
			cfg.max_frames = std::atoi(argv[++i]);
		} else {
			usage(argv[0]);
			return 2;
		}
	}

	if (std::strcmp(cfg.codec_name, "h264") != 0 &&
	    std::strcmp(cfg.codec_name, "h265") != 0 &&
	    std::strcmp(cfg.codec_name, "nv12") != 0) {
		std::fprintf(stderr,
			     "ERROR: unsupported --codec %s (expected h264, h265, or nv12)\n",
			     cfg.codec_name);
		return 2;
	}

	if (do_selftest)
		return run_selftest(selftest_out, cfg);
	if (do_bench_local)
		return run_bench_local(bench_frames);
	if (do_mock_serve)
		return run_mock_tcp_server(cfg);

#ifdef VISION_HOST_TEST
	std::fprintf(
		stderr,
		"ERROR: compiled with -DVISION_HOST_TEST (capture %s / enc %s disabled on host)\n",
		cfg.cap_dev, cfg.enc_dev);
	return 2;
#else
	return run_board_stream(cfg);
#endif
}
