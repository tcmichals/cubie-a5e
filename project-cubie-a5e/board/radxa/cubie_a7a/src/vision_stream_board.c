// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * vision_stream_board.c - Board-side CUBV v1 TCP framer & zero-copy V4L2/Cedrus streamer
 *
 * Implements the 32-byte CUBV v1 framed binary+JSON protocol matching
 * tools/vision_demo/protocol.py. Supports:
 *   --selftest [FILE]   Emit sample HELLO, H.264 VIDEO_FRAME, H.265 VIDEO_FRAME,
 *                       and DETECTIONS packets for wire-compatibility checks.
 *   --board a7z|a7a|a5e --codec h264|h265 --device /dev/video0 --enc /dev/video4
 *                       Stream ISP NV12 -> Cedrus H.264/H.265 zero-copy frames
 *                       over TCP/Wi-Fi (strictly fails if V4L2/CMA missing).
 *
 * Compile for host verification:
 *   gcc -std=c11 -Wall -Wextra -Werror -O2 -DVISION_HOST_TEST \
 *       vision_stream_board.c -o vision_stream_board
 */

#ifndef VISION_HOST_TEST
#define _GNU_SOURCE
#endif
#define _POSIX_C_SOURCE 200809L

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#ifndef VISION_HOST_TEST
#include <dlfcn.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <linux/i2c-dev.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <pthread.h>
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

#define CUBV_MAGIC0 'C'
#define CUBV_MAGIC1 'U'
#define CUBV_MAGIC2 'B'
#define CUBV_MAGIC3 'V'
#define CUBV_VERSION 1u
#define CUBV_MAX_PAYLOAD (16u * 1024u * 1024u)
#define CUBV_GLOBAL_CAM 0xFFu

enum cubv_msg_type {
	CUBV_MSG_HELLO = 1,
	CUBV_MSG_VIDEO_FRAME = 2,
	CUBV_MSG_DETECTIONS = 3,
	CUBV_MSG_STATS = 4,
	CUBV_MSG_ISP_PARAMS = 5,
	CUBV_MSG_ISP_STATS = 6,
};

enum cubv_flags {
	CUBV_FLAG_NONE = 0x00,
	CUBV_FLAG_KEYFRAME = 0x01,
	CUBV_FLAG_MOCK_SOURCE = 0x02,
};

enum cubv_codec {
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

_Static_assert(sizeof(struct cubv_header) == 32, "cubv_header must be exactly 32 bytes");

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
	const char *board;
	const char *codec_name;
	const char *cam_name;
	const char *position;
	const char *cap_dev;
	const char *cap_dev2;
	const char *enc_dev;
	const char *isp_params_dev;
	const char *isp_params_dev2;
	const char *sensor_subdev;
	const char *sensor_subdev2;
	const char *vcm_i2c;
	const char *vcm_i2c2;
	const char *npu_model;
	bool detect_cpu;
	uint8_t cam_id;
	uint16_t port;
	uint32_t width;
	uint32_t height;
	uint32_t fps;
	uint32_t bitrate_kbps;
	uint32_t gop;
	int qp;
	int max_frames;
};

static uint64_t monotonic_us(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)(ts.tv_nsec / 1000L);
}

static void put_le32(uint8_t *dst, uint32_t v)
{
	dst[0] = (uint8_t)(v & 0xFFu);
	dst[1] = (uint8_t)((v >> 8) & 0xFFu);
	dst[2] = (uint8_t)((v >> 16) & 0xFFu);
	dst[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static void put_le64(uint8_t *dst, uint64_t v)
{
	put_le32(dst, (uint32_t)(v & 0xFFFFFFFFu));
	put_le32(dst + 4, (uint32_t)(v >> 32));
}

static uint32_t get_le32(const uint8_t *src)
{
	return (uint32_t)src[0] |
	       ((uint32_t)src[1] << 8) |
	       ((uint32_t)src[2] << 16) |
	       ((uint32_t)src[3] << 24);
}

static uint64_t get_le64(const uint8_t *src)
{
	return (uint64_t)get_le32(src) | ((uint64_t)get_le32(src + 4) << 32);
}

static void cubv_encode_header(uint8_t out[32], const struct cubv_header *h)
{
	out[0] = h->magic[0];
	out[1] = h->magic[1];
	out[2] = h->magic[2];
	out[3] = h->magic[3];
	out[4] = h->version;
	out[5] = h->msg_type;
	out[6] = h->cam_id;
	out[7] = h->flags;
	put_le64(out + 8, h->seq);
	put_le64(out + 16, h->timestamp_us);
	put_le32(out + 24, h->codec);
	put_le32(out + 28, h->payload_len);
}

static int cubv_decode_header(const uint8_t raw[32], struct cubv_header *h)
{
	memcpy(h->magic, raw, 4);
	if (h->magic[0] != CUBV_MAGIC0 || h->magic[1] != CUBV_MAGIC1 ||
	    h->magic[2] != CUBV_MAGIC2 || h->magic[3] != CUBV_MAGIC3)
		return -EINVAL;
	h->version = raw[4];
	if (h->version != CUBV_VERSION)
		return -EPROTONOSUPPORT;
	h->msg_type = raw[5];
	h->cam_id = raw[6];
	h->flags = raw[7];
	h->seq = get_le64(raw + 8);
	h->timestamp_us = get_le64(raw + 16);
	h->codec = get_le32(raw + 24);
	h->payload_len = get_le32(raw + 28);
	if (h->payload_len > CUBV_MAX_PAYLOAD)
		return -EMSGSIZE;
	return 0;
}

static int writev_all(int fd, struct iovec *iov, int iovcnt)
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

		size_t rem = (size_t)n;

		while (idx < iovcnt && rem >= iov[idx].iov_len) {
			rem -= iov[idx].iov_len;
			idx++;
		}
		if (idx < iovcnt && rem > 0) {
			iov[idx].iov_base = (uint8_t *)iov[idx].iov_base + rem;
			iov[idx].iov_len -= rem;
		}
	}
	return 0;
}

static int cubv_send_packet(int fd, uint8_t msg_type, uint8_t cam_id, uint8_t flags,
			    uint64_t seq, uint64_t ts_us, uint32_t codec,
			    const void *payload, uint32_t payload_len)
{
	struct cubv_header hdr = {
		.magic = { CUBV_MAGIC0, CUBV_MAGIC1, CUBV_MAGIC2, CUBV_MAGIC3 },
		.version = CUBV_VERSION,
		.msg_type = msg_type,
		.cam_id = cam_id,
		.flags = flags,
		.seq = seq,
		.timestamp_us = ts_us,
		.codec = codec,
		.payload_len = payload_len,
	};
	uint8_t raw[32];

	if (payload_len > CUBV_MAX_PAYLOAD)
		return -EMSGSIZE;
	cubv_encode_header(raw, &hdr);

	struct iovec iov[2] = {
		{ .iov_base = raw, .iov_len = sizeof(raw) },
		{ .iov_base = (void *)(uintptr_t)payload, .iov_len = payload_len },
	};
	return writev_all(fd, iov, payload_len > 0 ? 2 : 1);
}

static int cubv_recv_exact(int fd, void *buf, size_t len)
{
	size_t off = 0;

	while (off < len) {
		ssize_t n = read(fd, (uint8_t *)buf + off, len - off);

		if (n < 0) {
			if (errno == EINTR)
				continue;
			return -errno;
		}
		if (n == 0)
			return -ECONNRESET;
		off += (size_t)n;
	}
	return 0;
}

static int cubv_recv_header(int fd, struct cubv_header *hdr)
{
	uint8_t raw[32];
	int rc = cubv_recv_exact(fd, raw, sizeof(raw));

	if (rc < 0)
		return rc;
	return cubv_decode_header(raw, hdr);
}

static int cubv_send_hello(int fd, uint8_t flags, const char *source, const struct stream_cfg *cfg)
{
	char json[768];
	const char *sensor_name = (strcmp(cfg->board, "a7z") == 0) ? "imx214" : "ov5647";
	int n;
	if (cfg->cap_dev2 && cfg->cap_dev2[0]) {
		n = snprintf(json, sizeof(json),
			 "{\"bitrate_kbps\":%u,\"board\":\"%s\",\"cameras\":["
			 "{\"bitrate_kbps\":%u,\"cam_id\":0,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,\"name\":\"CSI-R\",\"position\":\"right\",\"sensor\":\"%s\",\"width\":%u},"
			 "{\"bitrate_kbps\":%u,\"cam_id\":1,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,\"name\":\"CSI-L\",\"position\":\"left\",\"sensor\":\"%s\",\"width\":%u}"
			 "],\"codec\":\"%s\",\"mock\":%s,\"protocol\":\"CUBV/1\",\"sensor\":\"%s\",\"source\":\"%s\"}",
			 cfg->bitrate_kbps, cfg->board,
			 cfg->bitrate_kbps, cfg->codec_name, cfg->fps, cfg->height, sensor_name, cfg->width,
			 cfg->bitrate_kbps, cfg->codec_name, cfg->fps, cfg->height, sensor_name, cfg->width,
			 cfg->codec_name, (flags & CUBV_FLAG_MOCK_SOURCE) ? "true" : "false",
			 sensor_name, source);
	} else {
		n = snprintf(json, sizeof(json),
			 "{\"bitrate_kbps\":%u,\"board\":\"%s\",\"cameras\":[{\"bitrate_kbps\":%u,"
			 "\"cam_id\":%u,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,\"name\":\"%s\","
			 "\"position\":\"%s\",\"sensor\":\"%s\",\"width\":%u}],\"codec\":\"%s\",\"mock\":%s,"
			 "\"protocol\":\"CUBV/1\",\"sensor\":\"%s\",\"source\":\"%s\"}",
			 cfg->bitrate_kbps, cfg->board, cfg->bitrate_kbps,
			 cfg->cam_id, cfg->codec_name, cfg->fps, cfg->height, cfg->cam_name,
			 cfg->position, sensor_name, cfg->width, cfg->codec_name,
			 (flags & CUBV_FLAG_MOCK_SOURCE) ? "true" : "false",
			 sensor_name, source);
	}

	if (n < 0 || (size_t)n >= sizeof(json))
		return -ENOBUFS;
	return cubv_send_packet(fd, CUBV_MSG_HELLO, CUBV_GLOBAL_CAM, flags,
				0, monotonic_us(), CUBV_CODEC_JSON, json, (uint32_t)n);
}

static int cubv_format_detections_json(char *json, size_t json_sz, uint8_t cam_id,
				       uint64_t seq, uint64_t ts_us, double infer_ms,
				       const struct cubv_detection *dets, size_t count)
{
	int off = snprintf(json, json_sz,
			   "{\"cam_id\":%u,\"detections\":[", cam_id);

	if (off < 0 || (size_t)off >= json_sz)
		return -ENOBUFS;
	for (size_t i = 0; i < count; i++) {
		int n = snprintf(json + off, json_sz - (size_t)off,
				 "%s{\"class_id\":%d,\"label\":\"%s\",\"score\":%.4f,"
				 "\"x1\":%.4f,\"x2\":%.4f,\"y1\":%.4f,\"y2\":%.4f}",
				 i > 0 ? "," : "",
				 dets[i].class_id, dets[i].label, dets[i].score,
				 dets[i].x1, dets[i].x2, dets[i].y1, dets[i].y2);
		if (n < 0 || (size_t)(off + n) >= json_sz)
			return -ENOBUFS;
		off += n;
	}
	int tail = snprintf(json + off, json_sz - (size_t)off,
			    "],\"infer_ms\":%.2f,\"seq\":%llu,\"timestamp_us\":%llu}",
			    infer_ms, (unsigned long long)seq, (unsigned long long)ts_us);
	if (tail < 0 || (size_t)(off + tail) >= json_sz)
		return -ENOBUFS;
	return off + tail;
}

static int cubv_send_detections(int fd, uint8_t cam_id, uint8_t flags, uint64_t seq,
				uint64_t ts_us, double infer_ms,
				const struct cubv_detection *dets, size_t count)
{
	char json[2048];
	int off = cubv_format_detections_json(json, sizeof(json), cam_id, seq, ts_us,
					      infer_ms, dets, count);
	if (off < 0)
		return off;

	return cubv_send_packet(fd, CUBV_MSG_DETECTIONS, cam_id, flags,
				seq, ts_us, CUBV_CODEC_JSON, json, (uint32_t)off);
}

static int run_selftest(const char *out_path, const struct stream_cfg *cfg)
{
	int fd = STDOUT_FILENO;

	if (out_path && strcmp(out_path, "-") != 0) {
		fd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
		if (fd < 0) {
			perror("open selftest output");
			return 1;
		}
	}

	int rc = cubv_send_hello(fd, CUBV_FLAG_NONE, "board-c", cfg);
	if (rc == 0) {
		static const uint8_t sample_h264[] = { 0x00, 0x00, 0x00, 0x01, 0x65, 0x88, 0x84, 0x21 };

		rc = cubv_send_packet(fd, CUBV_MSG_VIDEO_FRAME, cfg->cam_id, CUBV_FLAG_KEYFRAME,
				      42, 123456789ULL, CUBV_CODEC_H264_ANNEXB,
				      sample_h264, sizeof(sample_h264));
	}
	if (rc == 0) {
		static const uint8_t sample_h265[] = { 0x00, 0x00, 0x00, 0x01, 0x26, 0x01, 0xAF, 0x08 };

		rc = cubv_send_packet(fd, CUBV_MSG_VIDEO_FRAME, cfg->cam_id, CUBV_FLAG_KEYFRAME,
				      43, 123490122ULL, CUBV_CODEC_H265_ANNEXB,
				      sample_h265, sizeof(sample_h265));
	}
	if (rc == 0) {
		const struct cubv_detection det = {
			.x1 = 0.125, .y1 = 0.25, .x2 = 0.625, .y2 = 0.75,
			.score = 0.93, .class_id = 1, .label = "drone",
		};

		rc = cubv_send_detections(fd, cfg->cam_id, CUBV_FLAG_NONE, 42, 123456789ULL,
					  5.25, &det, 1);
	}

	if (fd != STDOUT_FILENO)
		close(fd);
	if (rc < 0) {
		fprintf(stderr, "selftest write failed: %s\n", strerror(-rc));
		return 1;
	}
	return 0;
}

/* ---- Legacy pthread + malloc/memcpy + scalar NV12->RGB300 A/B benchmark ---- */

struct legacy_bench_q {
	pthread_mutex_t mtx;
	pthread_cond_t cv_nonempty;
	pthread_cond_t cv_nonfull;
	struct {
		uint8_t cam_id;
		uint64_t seq;
		uint64_t ts_us;
		uint32_t len;
		uint8_t *payload;
	} items[24];
	size_t head;
	size_t count;
	int fd;
	int producers_done;
};

struct legacy_prod_arg {
	struct legacy_bench_q *q;
	uint8_t cam_id;
	int frames;
};

struct legacy_drain_arg {
	int fd;
	uint64_t bytes;
	uint64_t packets;
};

static void legacy_scalar_nv12_with_3_copies(const uint8_t *nv12, uint32_t w, uint32_t h,
					     uint8_t *tfl_in)
{
	uint8_t tmp[300 * 300 * 3];
	uint8_t ctx_buf[300 * 300 * 3];
	uint8_t det_buf[300 * 300 * 3];
	const uint8_t *uv_plane = nv12 + (size_t)w * h;

	for (uint32_t y = 0; y < 300; y++) {
		uint32_t sy = (y * h) / 300;
		const uint8_t *y_row = nv12 + (size_t)sy * w;
		const uint8_t *uv_row = uv_plane + (size_t)(sy >> 1) * w;
		for (uint32_t x = 0; x < 300; x++) {
			uint32_t sx = (x * w) / 300;
			int Y = y_row[sx];
			int U = (int)uv_row[(sx & ~1u)] - 128;
			int V = (int)uv_row[(sx & ~1u) + 1u] - 128;
			int R = Y + ((359 * V) >> 8);
			int G = Y - ((88 * U + 183 * V) >> 8);
			int B = Y + ((454 * U) >> 8);
			if (R < 0) R = 0; else if (R > 255) R = 255;
			if (G < 0) G = 0; else if (G > 255) G = 255;
			if (B < 0) B = 0; else if (B > 255) B = 255;
			size_t idx = ((size_t)y * 300u + x) * 3u;
			tmp[idx] = (uint8_t)R;
			tmp[idx + 1u] = (uint8_t)G;
			tmp[idx + 2u] = (uint8_t)B;
		}
	}
	memcpy(ctx_buf, tmp, sizeof(tmp));
	memcpy(det_buf, ctx_buf, sizeof(ctx_buf));
	memcpy(tfl_in, det_buf, sizeof(det_buf));
}

static void *legacy_bench_tx_thread(void *arg)
{
	struct legacy_bench_q *q = (struct legacy_bench_q *)arg;

	for (;;) {
		pthread_mutex_lock(&q->mtx);
		while (q->count == 0 && q->producers_done < 2)
			pthread_cond_wait(&q->cv_nonempty, &q->mtx);
		if (q->count == 0 && q->producers_done >= 2) {
			pthread_mutex_unlock(&q->mtx);
			break;
		}
		uint8_t cid = q->items[q->head].cam_id;
		uint64_t seq = q->items[q->head].seq;
		uint64_t ts = q->items[q->head].ts_us;
		uint32_t len = q->items[q->head].len;
		uint8_t *ptr = q->items[q->head].payload;
		q->head = (q->head + 1u) % 24u;
		q->count--;
		pthread_cond_signal(&q->cv_nonfull);
		pthread_mutex_unlock(&q->mtx);

		int rc = cubv_send_packet(q->fd, CUBV_MSG_VIDEO_FRAME, cid, CUBV_FLAG_KEYFRAME,
					  seq, ts, CUBV_CODEC_H264_ANNEXB, ptr, len);
		free(ptr);
		if (rc < 0)
			break;
	}
	return NULL;
}

static void *legacy_bench_prod_thread(void *arg)
{
	struct legacy_prod_arg *pa = (struct legacy_prod_arg *)arg;
	struct legacy_bench_q *q = pa->q;
	uint8_t *src = malloc(32768);
	if (!src)
		return NULL;
	memset(src, pa->cam_id ? 0xA5 : 0x5A, 32768);

	for (int i = 0; i < pa->frames; i++) {
		uint8_t *copy = malloc(32768);
		if (!copy)
			break;
		memcpy(copy, src, 32768);

		pthread_mutex_lock(&q->mtx);
		while (q->count >= 24u)
			pthread_cond_wait(&q->cv_nonfull, &q->mtx);
		size_t tail = (q->head + q->count) % 24u;
		q->items[tail].cam_id = pa->cam_id;
		q->items[tail].seq = (uint64_t)i;
		q->items[tail].ts_us = monotonic_us();
		q->items[tail].len = 32768;
		q->items[tail].payload = copy;
		q->count++;
		pthread_cond_signal(&q->cv_nonempty);
		pthread_mutex_unlock(&q->mtx);
	}
	pthread_mutex_lock(&q->mtx);
	q->producers_done++;
	pthread_cond_broadcast(&q->cv_nonempty);
	pthread_mutex_unlock(&q->mtx);
	free(src);
	return NULL;
}

static void *legacy_bench_drain_thread(void *arg)
{
	struct legacy_drain_arg *da = (struct legacy_drain_arg *)arg;
	uint8_t *rbuf = malloc(131072);
	if (!rbuf)
		return NULL;

	for (;;) {
		struct cubv_header hdr;
		if (cubv_recv_header(da->fd, &hdr) < 0)
			break;
		size_t rem = hdr.payload_len;
		while (rem > 0) {
			size_t chunk = rem < 131072u ? rem : 131072u;
			ssize_t n = read(da->fd, rbuf, chunk);
			if (n <= 0) {
				free(rbuf);
				return NULL;
			}
			rem -= (size_t)n;
		}
		da->bytes += 32ULL + hdr.payload_len;
		da->packets += 1ULL;
	}
	free(rbuf);
	return NULL;
}

static int run_bench_local(int frames)
{
	if (frames <= 0)
		frames = 2000;

	const uint32_t w = 1920, h = 1080;
	size_t nv_sz = (size_t)w * h * 3u / 2u;
	uint8_t *nv12 = malloc(nv_sz);
	uint8_t *rgb = malloc(300u * 300u * 3u);
	if (!nv12 || !rgb) {
		free(nv12);
		free(rgb);
		return 1;
	}
	memset(nv12, 128, nv_sz);
	for (size_t i = 0; i < nv_sz; i += 7)
		nv12[i] = (uint8_t)((i * 31u) & 0xFFu);

	legacy_scalar_nv12_with_3_copies(nv12, w, h, rgb);
	const int nv12_iters = 200;
	uint64_t t_nv0 = monotonic_us();
	for (int i = 0; i < nv12_iters; i++)
		legacy_scalar_nv12_with_3_copies(nv12, w, h, rgb);
	double nv12_us = (double)(monotonic_us() - t_nv0) / (double)nv12_iters;
	free(nv12);
	free(rgb);

	int sv[2];
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv) < 0) {
		perror("socketpair");
		return 1;
	}
	int sndbuf = 256 * 1024;
	setsockopt(sv[0], SOL_SOCKET, SO_SNDBUF, &sndbuf, sizeof(sndbuf));
	setsockopt(sv[1], SOL_SOCKET, SO_RCVBUF, &sndbuf, sizeof(sndbuf));

	struct legacy_drain_arg da = { .fd = sv[1], .bytes = 0, .packets = 0 };
	pthread_t th_drain;
	pthread_create(&th_drain, NULL, legacy_bench_drain_thread, &da);

	struct rusage ru0, ru1;
	getrusage(RUSAGE_SELF, &ru0);
	uint64_t t0 = monotonic_us();

	struct legacy_bench_q q;
	memset(&q, 0, sizeof(q));
	pthread_mutex_init(&q.mtx, NULL);
	pthread_cond_init(&q.cv_nonempty, NULL);
	pthread_cond_init(&q.cv_nonfull, NULL);
	q.fd = sv[0];

	struct legacy_prod_arg p0 = { .q = &q, .cam_id = 0, .frames = frames };
	struct legacy_prod_arg p1 = { .q = &q, .cam_id = 1, .frames = frames };
	pthread_t th_tx, th_p0, th_p1;
	pthread_create(&th_tx, NULL, legacy_bench_tx_thread, &q);
	pthread_create(&th_p0, NULL, legacy_bench_prod_thread, &p0);
	pthread_create(&th_p1, NULL, legacy_bench_prod_thread, &p1);
	pthread_join(th_p0, NULL);
	pthread_join(th_p1, NULL);
	pthread_join(th_tx, NULL);
	close(sv[0]);
	pthread_join(th_drain, NULL);
	close(sv[1]);

	uint64_t wall_us = monotonic_us() - t0;
	getrusage(RUSAGE_SELF, &ru1);
	pthread_cond_destroy(&q.cv_nonempty);
	pthread_cond_destroy(&q.cv_nonfull);
	pthread_mutex_destroy(&q.mtx);

	uint64_t user_us =
		(uint64_t)(ru1.ru_utime.tv_sec - ru0.ru_utime.tv_sec) * 1000000ULL +
		(uint64_t)(ru1.ru_utime.tv_usec - ru0.ru_utime.tv_usec);
	uint64_t sys_us =
		(uint64_t)(ru1.ru_stime.tv_sec - ru0.ru_stime.tv_sec) * 1000000ULL +
		(uint64_t)(ru1.ru_stime.tv_usec - ru0.ru_stime.tv_usec);
	long ctx_sw = (ru1.ru_nvcsw - ru0.ru_nvcsw) + (ru1.ru_nivcsw - ru0.ru_nivcsw);
	double mb_s = ((double)da.bytes / (1024.0 * 1024.0)) / ((double)wall_us / 1e6);

	printf("{\"engine\":\"c11-pthread-malloc\",\"packets\":%llu,\"bytes\":%llu,"
	       "\"wall_ms\":%.2f,\"cpu_user_ms\":%.2f,\"cpu_sys_ms\":%.2f,"
	       "\"ctx_switches\":%ld,\"throughput_mb_s\":%.1f,\"nv12_to_rgb300_us\":%.1f}\n",
	       (unsigned long long)da.packets, (unsigned long long)da.bytes,
	       (double)wall_us / 1000.0, (double)user_us / 1000.0, (double)sys_us / 1000.0,
	       ctx_sw, mb_s, nv12_us);
	return 0;
}

#ifndef VISION_HOST_TEST
static int xioctl(int fh, unsigned long request, void *arg)
{
	int r;

	do {
		r = ioctl(fh, request, arg);
	} while (r == -1 && errno == EINTR);
	return r;
}

/* ---- Live ISP params (/dev/video2) + sensor exposure/gain + NPU SSD detector ---- */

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

static void apply_isp_and_sensor(const char *params_dev, const char *sensor_dev,
				 int blc, double r_gain, double g_gain, double b_gain,
				 int exposure_us, double analog_gain, int test_pattern)
{
	if (sensor_dev && sensor_dev[0]) {
		int sfd = open(sensor_dev, O_RDWR);
		if (sfd >= 0) {
			int exp_lines = exposure_us / 15;
			if (exp_lines < 16)
				exp_lines = 16;
			if (exp_lines > 3184)
				exp_lines = 3184;
			struct v4l2_control c = { .id = V4L2_CID_EXPOSURE, .value = exp_lines };
			xioctl(sfd, VIDIOC_S_CTRL, &c);
			if (analog_gain < 1.0)
				analog_gain = 1.0;
			int again = (int)(512.0 - 512.0 / analog_gain);
			if (again < 0)
				again = 0;
			if (again > 448)
				again = 448;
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

	int pfd = open(params_dev, O_RDWR);
	if (pfd < 0)
		return;

	struct v4l2_requestbuffers req = {
		.count = 1,
		.type = V4L2_BUF_TYPE_META_OUTPUT,
		.memory = V4L2_MEMORY_MMAP,
	};
	if (xioctl(pfd, VIDIOC_REQBUFS, &req) < 0) {
		close(pfd);
		return;
	}
	struct v4l2_buffer b = {
		.index = 0,
		.type = V4L2_BUF_TYPE_META_OUTPUT,
		.memory = V4L2_MEMORY_MMAP,
	};
	if (xioctl(pfd, VIDIOC_QUERYBUF, &b) < 0) {
		close(pfd);
		return;
	}
	void *map = mmap(NULL, b.length, PROT_READ | PROT_WRITE, MAP_SHARED, pfd, b.m.offset);
	if (map == MAP_FAILED) {
		close(pfd);
		return;
	}
	memset(map, 0, b.length);
	struct sun60i_isp_params_hdr *h = (struct sun60i_isp_params_hdr *)map;
	h->version = 1;
	h->module_en_update = 7; /* BLC | WB | CCM */
	h->module_ens = 7;
	h->module_cfg_update = 7;
	int16_t blc_s = (int16_t)(-abs(blc));
	h->blc[0] = blc_s;
	h->blc[1] = blc_s;
	h->blc[2] = blc_s;
	h->blc[3] = blc_s;
	int wr = (int)(r_gain * 256.0);
	int wg = (int)(g_gain * 256.0);
	int wb = (int)(b_gain * 256.0);
	if (wr < 64) wr = 64;
	if (wr > 4095) wr = 4095;
	if (wg < 64) wg = 64;
	if (wg > 4095) wg = 4095;
	if (wb < 64) wb = 64;
	if (wb > 4095) wb = 4095;
	h->wb[0] = (uint16_t)wr;
	h->wb[1] = (uint16_t)wg;
	h->wb[2] = (uint16_t)wg;
	h->wb[3] = (uint16_t)wb;
	static const int16_t ccm[9] = { 380, -85, -39, -60, 365, -49, -20, -115, 391 };
	memcpy(h->ccm_coeff, ccm, sizeof(ccm));
	h->ccm_offset[0] = 0;
	h->ccm_offset[1] = 0;
	h->ccm_offset[2] = 0;

	b.bytesused = b.length;
	int mtype = V4L2_BUF_TYPE_META_OUTPUT;
	if (xioctl(pfd, VIDIOC_QBUF, &b) == 0 && xioctl(pfd, VIDIOC_STREAMON, &mtype) == 0) {
		xioctl(pfd, VIDIOC_DQBUF, &b);
		xioctl(pfd, VIDIOC_STREAMOFF, &mtype);
	}
	munmap(map, b.length);
	close(pfd);
}

static bool json_get_double(const char *json, const char *key, double *out)
{
	char pat[64];
	snprintf(pat, sizeof(pat), "\"%s\"", key);
	const char *p = strstr(json, pat);
	if (!p)
		return false;
	p = strchr(p + strlen(pat), ':');
	if (!p)
		return false;
	p++;
	while (*p == ' ' || *p == '\t')
		p++;
	char *end = NULL;
	double v = strtod(p, &end);
	if (end == p)
		return false;
	*out = v;
	return true;
}

static void apply_dw9714_focus(const char *i2c_dev, int focus_pos)
{
	if (!i2c_dev || !i2c_dev[0] || focus_pos < 0)
		return;
	if (focus_pos > 1023)
		focus_pos = 1023;
	int fd = open(i2c_dev, O_RDWR);
	if (fd < 0)
		return;
	if (ioctl(fd, I2C_SLAVE_FORCE, 0x0c) == 0 || ioctl(fd, I2C_SLAVE, 0x0c) == 0) {
		uint8_t msg[2] = {
			(uint8_t)((focus_pos >> 4) & 0x3Fu),
			(uint8_t)((focus_pos & 0x0Fu) << 4),
		};
		ssize_t wr = write(fd, msg, 2);
		(void)wr;
	}
	close(fd);
}

static void poll_client_isp_params(int cli, const struct stream_cfg *cfg)
{
	struct pollfd pfd = { .fd = cli, .events = POLLIN };
	while (poll(&pfd, 1, 0) > 0 && (pfd.revents & POLLIN)) {
		struct cubv_header hdr;
		if (cubv_recv_header(cli, &hdr) < 0)
			return;
		if (hdr.payload_len > 65536u)
			return;
		char *buf = malloc(hdr.payload_len + 1u);
		if (!buf)
			return;
		size_t got = 0;
		while (got < hdr.payload_len) {
			ssize_t n = recv(cli, buf + got, hdr.payload_len - got, 0);
			if (n <= 0) {
				free(buf);
				return;
			}
			got += (size_t)n;
		}
		buf[hdr.payload_len] = '\0';
		if (hdr.msg_type == CUBV_MSG_ISP_PARAMS) {
			double blc = 264.0, rg = 1.05, gg = 1.0, bg = 2.65, exp_us = 36000.0, again = 10.0, focus = -1.0, tp = -1.0;
			json_get_double(buf, "blc", &blc);
			json_get_double(buf, "r_gain", &rg);
			json_get_double(buf, "g_gain", &gg);
			json_get_double(buf, "b_gain", &bg);
			json_get_double(buf, "exposure_us", &exp_us);
			json_get_double(buf, "analog_gain", &again);
			json_get_double(buf, "focus", &focus);
			json_get_double(buf, "test_pattern", &tp);
			fprintf(stderr, "ISP_PARAMS: blc=%d rg=%.2f gg=%.2f bg=%.2f exp=%d again=%.2f focus=%d tp=%d\n",
				(int)blc, rg, gg, bg, (int)exp_us, again, (int)focus, (int)tp);
			apply_isp_and_sensor(cfg->isp_params_dev, cfg->sensor_subdev,
					     (int)blc, rg, gg, bg, (int)exp_us, again, (int)tp);
			if (focus >= 0.0)
				apply_dw9714_focus(cfg->vcm_i2c, (int)focus);
			if (cfg->cap_dev2 && cfg->cap_dev2[0]) {
				apply_isp_and_sensor(cfg->isp_params_dev2, cfg->sensor_subdev2,
						     (int)blc, rg, gg, bg, (int)exp_us, again, (int)tp);
				if (focus >= 0.0)
					apply_dw9714_focus(cfg->vcm_i2c2, (int)focus);
			}
		}
		free(buf);
	}
}

/* ---- Optional TFLite + Teflon NPU SSD-MobileNetV1 object detector (dlopen) ---- */

static const char *coco_label(int cid)
{
	static const char *const labels[] = {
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
	if (cid >= 0 && (size_t)cid < sizeof(labels) / sizeof(labels[0]))
		return labels[cid];
	return "object";
}

struct npu_detector {
	void *tfl_lib;
	void *teflon_lib;
	void *model;
	void *opts;
	void *delegate;
	void *interp;
	void *(*get_input)(void *, int);
	const void *(*get_output)(const void *, int);
	void *(*tensor_data)(const void *);
	int (*invoke)(void *);
	void (*destroy_delegate)(void *);
	uint8_t rgb300[300 * 300 * 3];
};

static bool npu_detector_init(struct npu_detector *det, const char *model_path, bool use_cpu)
{
	memset(det, 0, sizeof(*det));
	if (!model_path || !model_path[0])
		return false;

	det->tfl_lib = dlopen("libtensorflow-lite.so", RTLD_LAZY);
	if (!use_cpu)
		det->teflon_lib = dlopen("/usr/lib/libteflon.so", RTLD_LAZY);
	if (!det->tfl_lib || (!use_cpu && !det->teflon_lib)) {
		fprintf(stderr, "WARN: TFLite/Teflon dlopen failed (%s)\n", dlerror());
		return false;
	}

	typedef void *(*fn_model_create)(const char *);
	typedef void *(*fn_opts_create)(void);
	typedef void (*fn_opts_threads)(void *, int);
	typedef void (*fn_opts_add_del)(void *, void *);
	typedef void *(*fn_interp_create)(void *, void *);
	typedef int (*fn_alloc)(void *);
	typedef void *(*fn_create_del)(char **, char **, size_t, void (*)(const char *));

	fn_model_create model_create = (fn_model_create)dlsym(det->tfl_lib, "TfLiteModelCreateFromFile");
	fn_opts_create opts_create = (fn_opts_create)dlsym(det->tfl_lib, "TfLiteInterpreterOptionsCreate");
	fn_opts_threads opts_threads = (fn_opts_threads)dlsym(det->tfl_lib, "TfLiteInterpreterOptionsSetNumThreads");
	fn_opts_add_del opts_add_del = (fn_opts_add_del)dlsym(det->tfl_lib, "TfLiteInterpreterOptionsAddDelegate");
	fn_interp_create interp_create = (fn_interp_create)dlsym(det->tfl_lib, "TfLiteInterpreterCreate");
	fn_alloc alloc_tensors = (fn_alloc)dlsym(det->tfl_lib, "TfLiteInterpreterAllocateTensors");
	det->get_input = (void *(*)(void *, int))dlsym(det->tfl_lib, "TfLiteInterpreterGetInputTensor");
	det->get_output = (const void *(*)(const void *, int))dlsym(det->tfl_lib, "TfLiteInterpreterGetOutputTensor");
	det->tensor_data = (void *(*)(const void *))dlsym(det->tfl_lib, "TfLiteTensorData");
	det->invoke = (int (*)(void *))dlsym(det->tfl_lib, "TfLiteInterpreterInvoke");
	fn_create_del create_del = det->teflon_lib ? (fn_create_del)dlsym(det->teflon_lib, "tflite_plugin_create_delegate") : NULL;
	det->destroy_delegate = det->teflon_lib ? (void (*)(void *))dlsym(det->teflon_lib, "tflite_plugin_destroy_delegate") : NULL;

	if (!model_create || !opts_create || !interp_create || !alloc_tensors ||
	    !det->get_input || !det->get_output || !det->tensor_data || !det->invoke) {
		fprintf(stderr, "WARN: TFLite dlsym missing\n");
		return false;
	}

	det->model = model_create(model_path);
	if (!det->model) {
		fprintf(stderr, "WARN: failed to load model %s\n", model_path);
		return false;
	}
	det->opts = opts_create();
	if (opts_threads)
		opts_threads(det->opts, use_cpu ? 4 : 1);
	if (!use_cpu && create_del) {
		det->delegate = create_del(NULL, NULL, 0, NULL);
		if (det->delegate && opts_add_del)
			opts_add_del(det->opts, det->delegate);
	}
	det->interp = interp_create(det->model, det->opts);
	if (!det->interp || alloc_tensors(det->interp) != 0) {
		fprintf(stderr, "WARN: TFLite interpreter init failed\n");
		return false;
	}
	fprintf(stderr, "SSD-MobileNetV1 loaded (%s): %s\n", use_cpu ? "CPU 4T" : "NPU libteflon.so", model_path);
	return true;
}

static void nv12_to_rgb300(const uint8_t *nv12, uint32_t w, uint32_t h, uint8_t *rgb)
{
	const uint8_t *uv_plane = nv12 + (size_t)w * h;
	for (uint32_t y = 0; y < 300; y++) {
		uint32_t sy = (y * h) / 300;
		const uint8_t *y_row = nv12 + (size_t)sy * w;
		const uint8_t *uv_row = uv_plane + (size_t)(sy >> 1) * w;
		for (uint32_t x = 0; x < 300; x++) {
			uint32_t sx = (x * w) / 300;
			int Y = y_row[sx];
			int U = (int)uv_row[(sx & ~1u)] - 128;
			int V = (int)uv_row[(sx & ~1u) + 1u] - 128;
			int R = Y + ((359 * V) >> 8);
			int G = Y - ((88 * U + 183 * V) >> 8);
			int B = Y + ((454 * U) >> 8);
			if (R < 0) R = 0; else if (R > 255) R = 255;
			if (G < 0) G = 0; else if (G > 255) G = 255;
			if (B < 0) B = 0; else if (B > 255) B = 255;
			size_t idx = ((size_t)y * 300u + x) * 3u;
			rgb[idx] = (uint8_t)R;
			rgb[idx + 1u] = (uint8_t)G;
			rgb[idx + 2u] = (uint8_t)B;
		}
	}
}

static void pin_current_thread_cpus(const char *role, const int *cpus, size_t count)
{
	long ncpu = sysconf(_SC_NPROCESSORS_ONLN);
	if (ncpu <= 0)
		return;
	cpu_set_t set;
	CPU_ZERO(&set);
	size_t added = 0;
	for (size_t i = 0; i < count; i++) {
		if (cpus[i] >= 0 && cpus[i] < (int)ncpu) {
			CPU_SET((size_t)cpus[i], &set);
			added++;
		}
	}
	if (added == 0)
		return;
	if (sched_setaffinity(0, sizeof(set), &set) == 0) {
		fprintf(stderr, "AFFINITY: %-10s pinned to A55 cpu", role);
		for (size_t i = 0; i < count; i++) {
			if (cpus[i] >= 0 && cpus[i] < (int)ncpu)
				fprintf(stderr, "%s%d", i == 0 ? " " : ",", cpus[i]);
		}
		fprintf(stderr, "\n");
	}
}

/* ---- Bounded async TX packet queue (dedicated A55 Wi-Fi sender thread) ---- */

enum { TX_QUEUE_CAP = 24 };

struct tx_item {
	uint8_t msg_type;
	uint8_t cam_id;
	uint8_t flags;
	uint64_t seq;
	uint64_t ts_us;
	uint32_t codec;
	uint32_t payload_len;
	uint8_t *payload;
};

struct tx_queue {
	pthread_mutex_t mtx;
	pthread_cond_t cv;
	struct tx_item items[TX_QUEUE_CAP];
	size_t head;
	size_t count;
	uint64_t dropped_video;
	int cli;
	volatile int *stop_flag;
};

static void tx_queue_init(struct tx_queue *q, int cli, volatile int *stop_flag)
{
	memset(q, 0, sizeof(*q));
	pthread_mutex_init(&q->mtx, NULL);
	pthread_cond_init(&q->cv, NULL);
	q->cli = cli;
	q->stop_flag = stop_flag;
}

static void tx_queue_wake(struct tx_queue *q)
{
	pthread_mutex_lock(&q->mtx);
	pthread_cond_broadcast(&q->cv);
	pthread_mutex_unlock(&q->mtx);
}

static void tx_queue_destroy(struct tx_queue *q)
{
	pthread_mutex_lock(&q->mtx);
	while (q->count > 0) {
		free(q->items[q->head].payload);
		q->items[q->head].payload = NULL;
		q->head = (q->head + 1u) % TX_QUEUE_CAP;
		q->count--;
	}
	pthread_mutex_unlock(&q->mtx);
	pthread_cond_destroy(&q->cv);
	pthread_mutex_destroy(&q->mtx);
}

static int tx_queue_enqueue(struct tx_queue *q, uint8_t msg_type, uint8_t cam_id,
			    uint8_t flags, uint64_t seq, uint64_t ts_us, uint32_t codec,
			    const void *payload, uint32_t payload_len)
{
	if (*q->stop_flag)
		return -EPIPE;
	if (payload_len > CUBV_MAX_PAYLOAD)
		return -EMSGSIZE;

	uint8_t *copy = NULL;
	if (payload_len > 0) {
		copy = malloc(payload_len);
		if (!copy)
			return -ENOMEM;
		memcpy(copy, payload, payload_len);
	}

	pthread_mutex_lock(&q->mtx);
	if (*q->stop_flag) {
		pthread_mutex_unlock(&q->mtx);
		free(copy);
		return -EPIPE;
	}
	if (q->count >= TX_QUEUE_CAP) {
		bool is_drop_ok = (msg_type == CUBV_MSG_VIDEO_FRAME &&
				   !(flags & CUBV_FLAG_KEYFRAME));
		if (is_drop_ok) {
			q->dropped_video++;
			pthread_mutex_unlock(&q->mtx);
			free(copy);
			return 0;
		}
		/* Evict oldest item to keep keyframes/detections/stats flowing */
		free(q->items[q->head].payload);
		q->items[q->head].payload = NULL;
		q->head = (q->head + 1u) % TX_QUEUE_CAP;
		q->count--;
		q->dropped_video++;
	}
	size_t tail = (q->head + q->count) % TX_QUEUE_CAP;
	q->items[tail] = (struct tx_item){
		.msg_type = msg_type,
		.cam_id = cam_id,
		.flags = flags,
		.seq = seq,
		.ts_us = ts_us,
		.codec = codec,
		.payload_len = payload_len,
		.payload = copy,
	};
	q->count++;
	pthread_cond_signal(&q->cv);
	pthread_mutex_unlock(&q->mtx);
	return 0;
}

static void *tx_worker_thread(void *arg)
{
	struct tx_queue *q = (struct tx_queue *)arg;
	static const int a55_tx[] = { 1 };
	pin_current_thread_cpus("tx-wifi", a55_tx, 1);

	for (;;) {
		pthread_mutex_lock(&q->mtx);
		while (q->count == 0 && !(*q->stop_flag))
			pthread_cond_wait(&q->cv, &q->mtx);
		if (q->count == 0 && *q->stop_flag) {
			pthread_mutex_unlock(&q->mtx);
			break;
		}
		struct tx_item it = q->items[q->head];
		q->items[q->head].payload = NULL;
		q->head = (q->head + 1u) % TX_QUEUE_CAP;
		q->count--;
		pthread_mutex_unlock(&q->mtx);

		int rc = cubv_send_packet(q->cli, it.msg_type, it.cam_id, it.flags,
					  it.seq, it.ts_us, it.codec,
					  it.payload, it.payload_len);
		free(it.payload);
		if (rc < 0) {
			*q->stop_flag = 1;
			break;
		}
	}
	return NULL;
}

/* ---- Latest-frame async NPU worker (dedicated A55 cluster cores 3-5) ---- */

struct npu_async_ctx {
	const struct stream_cfg *cfg;
	struct tx_queue *txq;
	volatile int *stop_flag;
	pthread_mutex_t mtx;
	pthread_cond_t cv;
	bool ready;
	bool has_frame;
	uint8_t cam_id;
	uint64_t seq;
	uint64_t ts_us;
	uint8_t rgb300[300 * 300 * 3];
};

static void npu_async_init(struct npu_async_ctx *ctx, const struct stream_cfg *cfg,
			   struct tx_queue *txq, volatile int *stop_flag)
{
	memset(ctx, 0, sizeof(*ctx));
	ctx->cfg = cfg;
	ctx->txq = txq;
	ctx->stop_flag = stop_flag;
	pthread_mutex_init(&ctx->mtx, NULL);
	pthread_cond_init(&ctx->cv, NULL);
}

static void npu_async_wake(struct npu_async_ctx *ctx)
{
	pthread_mutex_lock(&ctx->mtx);
	pthread_cond_broadcast(&ctx->cv);
	pthread_mutex_unlock(&ctx->mtx);
}

static void npu_async_destroy(struct npu_async_ctx *ctx)
{
	pthread_cond_destroy(&ctx->cv);
	pthread_mutex_destroy(&ctx->mtx);
}

static bool npu_async_wants_frame(struct npu_async_ctx *ctx)
{
	if (!ctx)
		return false;
	bool want = false;
	if (pthread_mutex_trylock(&ctx->mtx) == 0) {
		want = ctx->ready && !ctx->has_frame;
		pthread_mutex_unlock(&ctx->mtx);
	}
	return want;
}

static void npu_async_submit_nv12(struct npu_async_ctx *ctx, uint8_t cam_id,
				  uint64_t seq, uint64_t ts_us,
				  const uint8_t *nv12, uint32_t w, uint32_t h)
{
	uint8_t tmp[300 * 300 * 3];
	nv12_to_rgb300(nv12, w, h, tmp);

	pthread_mutex_lock(&ctx->mtx);
	if (ctx->ready && !ctx->has_frame) {
		memcpy(ctx->rgb300, tmp, sizeof(tmp));
		ctx->cam_id = cam_id;
		ctx->seq = seq;
		ctx->ts_us = ts_us;
		ctx->has_frame = true;
		pthread_cond_signal(&ctx->cv);
	}
	pthread_mutex_unlock(&ctx->mtx);
}

static void *npu_worker_thread(void *arg)
{
	struct npu_async_ctx *ctx = (struct npu_async_ctx *)arg;
	static const int a55_npu_1[] = { 2 };
	static const int a55_cpu_4[] = { 2, 3, 4, 5 };
	if (ctx->cfg->detect_cpu)
		pin_current_thread_cpus("cpu-det", a55_cpu_4, 4);
	else
		pin_current_thread_cpus("npu-det", a55_npu_1, 1);

	struct npu_detector det;
	if (!npu_detector_init(&det, ctx->cfg->npu_model, ctx->cfg->detect_cpu))
		return NULL;

	pthread_mutex_lock(&ctx->mtx);
	ctx->ready = true;
	pthread_mutex_unlock(&ctx->mtx);

	for (;;) {
		uint8_t cam_id = 0;
		uint64_t seq = 0, ts_us = 0;

		pthread_mutex_lock(&ctx->mtx);
		while (!ctx->has_frame && !(*ctx->stop_flag))
			pthread_cond_wait(&ctx->cv, &ctx->mtx);
		if (*ctx->stop_flag) {
			pthread_mutex_unlock(&ctx->mtx);
			break;
		}
		memcpy(det.rgb300, ctx->rgb300, sizeof(det.rgb300));
		cam_id = ctx->cam_id;
		seq = ctx->seq;
		ts_us = ctx->ts_us;
		ctx->has_frame = false;
		pthread_mutex_unlock(&ctx->mtx);

		void *in_t = det.get_input(det.interp, 0);
		memcpy(det.tensor_data(in_t), det.rgb300, sizeof(det.rgb300));

		uint64_t t0 = monotonic_us();
		if (det.invoke(det.interp) != 0)
			continue;
		double infer_ms = (double)(monotonic_us() - t0) / 1000.0;

		const float *boxes = (const float *)det.tensor_data(det.get_output(det.interp, 0));
		const float *classes = (const float *)det.tensor_data(det.get_output(det.interp, 1));
		const float *scores = (const float *)det.tensor_data(det.get_output(det.interp, 2));
		const float *count_f = (const float *)det.tensor_data(det.get_output(det.interp, 3));
		int n = count_f ? (int)(*count_f) : 0;
		if (n > 10)
			n = 10;

		struct cubv_detection dets[10];
		size_t ndets = 0;
		for (int i = 0; i < n; i++) {
			if (scores[i] < 0.40f)
				continue;
			int cid = (int)classes[i];
			dets[ndets].y1 = boxes[i * 4 + 0];
			dets[ndets].x1 = boxes[i * 4 + 1];
			dets[ndets].y2 = boxes[i * 4 + 2];
			dets[ndets].x2 = boxes[i * 4 + 3];
			dets[ndets].score = scores[i];
			dets[ndets].class_id = cid;
			dets[ndets].label = coco_label(cid);
			ndets++;
		}
		char json[2048];
		int off = cubv_format_detections_json(json, sizeof(json), cam_id, seq,
						      ts_us, infer_ms, dets, ndets);
		if (off > 0) {
			tx_queue_enqueue(ctx->txq, CUBV_MSG_DETECTIONS, cam_id,
					 CUBV_FLAG_NONE, seq, ts_us, CUBV_CODEC_JSON,
					 json, (uint32_t)off);
		}
	}
	return NULL;
}

static void read_board_cpu_temp(uint64_t *prev_total, uint64_t *prev_idle,
				double *cpu_pct, double *temp_c)
{
	*cpu_pct = 0.0;
	*temp_c = 0.0;
	FILE *f = fopen("/proc/stat", "r");
	if (f) {
		unsigned long long u = 0, n = 0, s = 0, id = 0, io = 0, irq = 0, sirq = 0;
		if (fscanf(f, "cpu %llu %llu %llu %llu %llu %llu %llu",
			   &u, &n, &s, &id, &io, &irq, &sirq) >= 4) {
			uint64_t idle = id + io;
			uint64_t total = u + n + s + idle + irq + sirq;
			if (*prev_total > 0 && total > *prev_total) {
				uint64_t dt = total - *prev_total;
				uint64_t di = idle - *prev_idle;
				*cpu_pct = 100.0 * (double)(dt - di) / (double)dt;
			}
			*prev_total = total;
			*prev_idle = idle;
		}
		fclose(f);
	}
	f = fopen("/sys/class/thermal/thermal_zone0/temp", "r");
	if (f) {
		long mc = 0;
		if (fscanf(f, "%ld", &mc) == 1)
			*temp_c = (double)mc / 1000.0;
		fclose(f);
	}
}

struct cam_worker_ctx {
	const struct stream_cfg *cfg;
	const char *cap_dev;
	const char *isp_params_dev;
	const char *sensor_subdev;
	uint8_t cam_id;
	int a55_cpu;
	struct npu_async_ctx *npu;
	struct tx_queue *txq;
	volatile int *stop_flag;
};

static void *cam_worker_thread(void *arg)
{
	struct cam_worker_ctx *w = (struct cam_worker_ctx *)arg;
	char role[16];
	snprintf(role, sizeof(role), "cam-%u", w->cam_id);
	pin_current_thread_cpus(role, &w->a55_cpu, 1);

	const struct stream_cfg *cfg = w->cfg;
	const bool is_raw_nv12 = strcmp(cfg->codec_name, "nv12") == 0;
	const bool is_hevc = strcmp(cfg->codec_name, "h265") == 0;
	const uint32_t v4l2_codec = is_hevc ? V4L2_PIX_FMT_HEVC : V4L2_PIX_FMT_H264;
	const uint32_t cubv_codec = is_raw_nv12
		? CUBV_CODEC_NV12_RAW
		: (is_hevc ? CUBV_CODEC_H265_ANNEXB : CUBV_CODEC_H264_ANNEXB);

	int cap_fd = open(w->cap_dev, O_RDWR);
	if (cap_fd < 0) {
		fprintf(stderr, "ERROR: open capture %s failed: %s\n", w->cap_dev, strerror(errno));
		*w->stop_flag = 1;
		return NULL;
	}
	int enc_fd = -1;
	if (!is_raw_nv12) {
		enc_fd = open(cfg->enc_dev, O_RDWR);
		if (enc_fd < 0) {
			fprintf(stderr, "ERROR: open encoder %s failed: %s\n", cfg->enc_dev, strerror(errno));
			close(cap_fd);
			*w->stop_flag = 1;
			return NULL;
		}
	}
	int heap_fd = open("/dev/dma_heap/default_cma_region", O_RDWR);
	if (heap_fd < 0) {
		perror("open default_cma_region");
		if (enc_fd >= 0) close(enc_fd);
		close(cap_fd);
		*w->stop_flag = 1;
		return NULL;
	}

	enum { NUM_BUFS = 4 };
	const size_t nv12_size = (size_t)cfg->width * cfg->height * 3 / 2;
	const size_t buf_size = ((nv12_size + 4095u) & ~4095u);
	int buf_fds[NUM_BUFS];
	uint8_t *buf_maps[NUM_BUFS];

	for (int i = 0; i < NUM_BUFS; i++) {
		struct dma_heap_allocation_data alloc = {
			.len = buf_size,
			.fd_flags = O_RDWR | O_CLOEXEC,
		};
		if (xioctl(heap_fd, DMA_HEAP_IOCTL_ALLOC, &alloc) < 0) {
			perror("DMA_HEAP_IOCTL_ALLOC");
			close(heap_fd);
			*w->stop_flag = 1;
			return NULL;
		}
		buf_fds[i] = (int)alloc.fd;
		buf_maps[i] = mmap(NULL, buf_size, PROT_READ, MAP_SHARED, buf_fds[i], 0);
	}
	close(heap_fd);

	struct v4l2_format cap_fmt = {
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
		.fmt.pix.width = cfg->width,
		.fmt.pix.height = cfg->height,
		.fmt.pix.pixelformat = V4L2_PIX_FMT_NV12,
		.fmt.pix.field = V4L2_FIELD_NONE,
	};
	if (xioctl(cap_fd, VIDIOC_S_FMT, &cap_fmt) < 0) {
		perror("capture VIDIOC_S_FMT");
		*w->stop_flag = 1;
		return NULL;
	}
	struct v4l2_requestbuffers cap_req = {
		.count = NUM_BUFS,
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
		.memory = V4L2_MEMORY_DMABUF,
	};
	if (xioctl(cap_fd, VIDIOC_REQBUFS, &cap_req) < 0) {
		perror("capture VIDIOC_REQBUFS");
		*w->stop_flag = 1;
		return NULL;
	}

	struct { void *start; size_t length; } enc_cap_bufs[NUM_BUFS];
	memset(enc_cap_bufs, 0, sizeof(enc_cap_bufs));

	if (!is_raw_nv12) {
		struct v4l2_format enc_out_fmt = {
			.type = V4L2_BUF_TYPE_VIDEO_OUTPUT,
			.fmt.pix.width = cfg->width,
			.fmt.pix.height = cfg->height,
			.fmt.pix.pixelformat = V4L2_PIX_FMT_NV12,
			.fmt.pix.field = V4L2_FIELD_NONE,
		};
		struct v4l2_format enc_cap_fmt = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
			.fmt.pix.pixelformat = v4l2_codec,
		};
		if (xioctl(enc_fd, VIDIOC_S_FMT, &enc_out_fmt) < 0 ||
		    xioctl(enc_fd, VIDIOC_S_FMT, &enc_cap_fmt) < 0) {
			perror("encoder VIDIOC_S_FMT");
			*w->stop_flag = 1;
			return NULL;
		}
		struct v4l2_control ctrl = { .id = V4L2_CID_MPEG_VIDEO_BITRATE, .value = (int32_t)(cfg->bitrate_kbps * 1000u) };
		xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);
		ctrl.id = V4L2_CID_MPEG_VIDEO_GOP_SIZE; ctrl.value = (int32_t)cfg->gop;
		xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);
		const int qp = (cfg->qp >= 10 && cfg->qp <= 45) ? cfg->qp : 18;
		const struct { uint32_t id; int32_t val; } enc_ctrls[] = {
			{ V4L2_CID_MPEG_VIDEO_H264_I_FRAME_QP, qp },
			{ V4L2_CID_MPEG_VIDEO_H264_P_FRAME_QP, qp + 2 },
			{ V4L2_CID_MPEG_VIDEO_H264_CHROMA_QP_INDEX_OFFSET, 0 },
			{ V4L2_CID_MPEG_VIDEO_H264_ENTROPY_MODE, V4L2_MPEG_VIDEO_H264_ENTROPY_MODE_CABAC },
			{ V4L2_CID_MPEG_VIDEO_HEVC_I_FRAME_QP, qp },
			{ V4L2_CID_MPEG_VIDEO_HEVC_P_FRAME_QP, qp + 2 },
			{ V4L2_CID_MPEG_VIDEO_PREPEND_SPSPPS_TO_IDR, 1 },
		};
		for (size_t c = 0; c < sizeof(enc_ctrls) / sizeof(enc_ctrls[0]); c++) {
			ctrl.id = enc_ctrls[c].id; ctrl.value = enc_ctrls[c].val;
			xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);
		}
		struct v4l2_requestbuffers eo = { .count = NUM_BUFS, .type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .memory = V4L2_MEMORY_DMABUF };
		struct v4l2_requestbuffers ec = { .count = NUM_BUFS, .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_MMAP };
		if (xioctl(enc_fd, VIDIOC_REQBUFS, &eo) < 0 || xioctl(enc_fd, VIDIOC_REQBUFS, &ec) < 0) {
			perror("encoder VIDIOC_REQBUFS");
			*w->stop_flag = 1;
			return NULL;
		}
		for (int i = 0; i < NUM_BUFS; i++) {
			struct v4l2_buffer b = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_MMAP, .index = (uint32_t)i };
			if (xioctl(enc_fd, VIDIOC_QUERYBUF, &b) < 0) { *w->stop_flag = 1; return NULL; }
			enc_cap_bufs[i].length = b.length;
			enc_cap_bufs[i].start = mmap(NULL, b.length, PROT_READ, MAP_SHARED, enc_fd, b.m.offset);
			if (enc_cap_bufs[i].start == MAP_FAILED || xioctl(enc_fd, VIDIOC_QBUF, &b) < 0) { *w->stop_flag = 1; return NULL; }
		}
	}

	for (int i = 0; i < NUM_BUFS; i++) {
		struct v4l2_buffer b = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_DMABUF,
			.index = (uint32_t)i, .m.fd = buf_fds[i], .length = (uint32_t)buf_size,
		};
		if (xioctl(cap_fd, VIDIOC_QBUF, &b) < 0) { *w->stop_flag = 1; return NULL; }
	}

	int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	if (xioctl(cap_fd, VIDIOC_STREAMON, &type) < 0) {
		perror("capture STREAMON");
		*w->stop_flag = 1;
		return NULL;
	}
	if (!is_raw_nv12) {
		type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
		if (xioctl(enc_fd, VIDIOC_STREAMON, &type) < 0) { *w->stop_flag = 1; return NULL; }
		type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		if (xioctl(enc_fd, VIDIOC_STREAMON, &type) < 0) { *w->stop_flag = 1; return NULL; }
	}

	apply_isp_and_sensor(w->isp_params_dev, w->sensor_subdev, 264, 1.05, 1.0, 2.65, 36000, 10.0, -1);

	for (uint64_t seq = 0; !(*w->stop_flag) && (cfg->max_frames <= 0 || seq < (uint64_t)cfg->max_frames); seq++) {
		struct v4l2_buffer cap_b = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_DMABUF };
		if (xioctl(cap_fd, VIDIOC_DQBUF, &cap_b) < 0)
			break;
		uint64_t ts_us = monotonic_us();
		int rc = 0;

		if (is_raw_nv12) {
			struct dma_buf_sync sync = { .flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ };
			ioctl(buf_fds[cap_b.index], DMA_BUF_IOCTL_SYNC, &sync);
			rc = tx_queue_enqueue(w->txq, CUBV_MSG_VIDEO_FRAME, w->cam_id,
					      CUBV_FLAG_KEYFRAME, seq, ts_us,
					      cubv_codec, buf_maps[cap_b.index], (uint32_t)nv12_size);
			sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
			ioctl(buf_fds[cap_b.index], DMA_BUF_IOCTL_SYNC, &sync);
		} else {
			struct v4l2_buffer enc_out_b = {
				.type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .memory = V4L2_MEMORY_DMABUF,
				.index = cap_b.index, .m.fd = buf_fds[cap_b.index],
				.length = (uint32_t)buf_size, .bytesused = (uint32_t)nv12_size,
				.timestamp = cap_b.timestamp,
			};
			if (xioctl(enc_fd, VIDIOC_QBUF, &enc_out_b) < 0)
				break;
			struct v4l2_buffer enc_cap_b = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_MMAP };
			if (xioctl(enc_fd, VIDIOC_DQBUF, &enc_cap_b) < 0)
				break;
			uint8_t flags = (enc_cap_b.flags & V4L2_BUF_FLAG_KEYFRAME) ? CUBV_FLAG_KEYFRAME : 0;
			rc = tx_queue_enqueue(w->txq, CUBV_MSG_VIDEO_FRAME, w->cam_id, flags, seq, ts_us,
					      cubv_codec, enc_cap_bufs[enc_cap_b.index].start, enc_cap_b.bytesused);
			xioctl(enc_fd, VIDIOC_QBUF, &enc_cap_b);
			xioctl(enc_fd, VIDIOC_DQBUF, &enc_out_b);
		}

		if (rc == 0 && w->npu && npu_async_wants_frame(w->npu) &&
		    buf_maps[cap_b.index] != MAP_FAILED) {
			struct dma_buf_sync sync = { .flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ };
			ioctl(buf_fds[cap_b.index], DMA_BUF_IOCTL_SYNC, &sync);
			npu_async_submit_nv12(w->npu, w->cam_id, seq, ts_us,
					      buf_maps[cap_b.index], cfg->width, cfg->height);
			sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
			ioctl(buf_fds[cap_b.index], DMA_BUF_IOCTL_SYNC, &sync);
		}

		cap_b.m.fd = buf_fds[cap_b.index];
		cap_b.length = (uint32_t)buf_size;
		xioctl(cap_fd, VIDIOC_QBUF, &cap_b);
		if (rc < 0)
			break;
	}

	*w->stop_flag = 1;
	tx_queue_wake(w->txq);
	if (w->npu)
		npu_async_wake(w->npu);
	type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	xioctl(cap_fd, VIDIOC_STREAMOFF, &type);
	if (enc_fd >= 0) {
		xioctl(enc_fd, VIDIOC_STREAMOFF, &type);
		type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
		xioctl(enc_fd, VIDIOC_STREAMOFF, &type);
		close(enc_fd);
	}
	for (int i = 0; i < NUM_BUFS; i++) {
		if (buf_maps[i] && buf_maps[i] != MAP_FAILED)
			munmap(buf_maps[i], buf_size);
		close(buf_fds[i]);
	}
	close(cap_fd);
	return NULL;
}

static int run_board_stream(const struct stream_cfg *cfg)
{
	const bool is_raw_nv12 = strcmp(cfg->codec_name, "nv12") == 0;
	const bool is_dual = (cfg->cap_dev2 && cfg->cap_dev2[0]);
	const bool has_npu = (cfg->npu_model && cfg->npu_model[0]);

	static const int a55_main[] = { 1 };
	pin_current_thread_cpus("ctrl-stat", a55_main, 1);

	int srv = socket(AF_INET, SOCK_STREAM, 0);
	int one = 1;
	setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	struct sockaddr_in addr = {
		.sin_family = AF_INET,
		.sin_addr.s_addr = htonl(INADDR_ANY),
		.sin_port = htons(cfg->port),
	};
	if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) < 0 || listen(srv, 2) < 0) {
		perror("bind/listen");
		return 1;
	}
	printf("LISTENING %u\n", cfg->port);
	fflush(stdout);

	int cli = accept(srv, NULL, NULL);
	if (cli < 0) {
		perror("accept");
		close(srv);
		return 1;
	}
	setsockopt(cli, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	int sndbuf = 512 * 1024;
	setsockopt(cli, SOL_SOCKET, SO_SNDBUF, &sndbuf, sizeof(sndbuf));

	if (cubv_send_hello(cli, CUBV_FLAG_NONE, is_raw_nv12 ? "v4l2-raw" : "v4l2-cedrus", cfg) < 0) {
		perror("cubv_send_hello");
		close(cli);
		close(srv);
		return 1;
	}

	volatile int stop_flag = 0;
	struct tx_queue txq;
	tx_queue_init(&txq, cli, &stop_flag);
	pthread_t th_tx;
	pthread_create(&th_tx, NULL, tx_worker_thread, &txq);

	struct npu_async_ctx npu_ctx;
	pthread_t th_npu;
	if (has_npu) {
		npu_async_init(&npu_ctx, cfg, &txq, &stop_flag);
		pthread_create(&th_npu, NULL, npu_worker_thread, &npu_ctx);
	}

	struct cam_worker_ctx w0 = {
		.cfg = cfg, .cap_dev = cfg->cap_dev,
		.isp_params_dev = cfg->isp_params_dev, .sensor_subdev = cfg->sensor_subdev,
		.cam_id = is_dual ? 0 : cfg->cam_id, .a55_cpu = 0,
		.npu = has_npu ? &npu_ctx : NULL, .txq = &txq, .stop_flag = &stop_flag,
	};
	pthread_t th0, th1;
	pthread_create(&th0, NULL, cam_worker_thread, &w0);

	struct cam_worker_ctx w1 = {
		.cfg = cfg, .cap_dev = cfg->cap_dev2,
		.isp_params_dev = cfg->isp_params_dev2, .sensor_subdev = cfg->sensor_subdev2,
		.cam_id = 1, .a55_cpu = 0,
		.npu = NULL, .txq = &txq, .stop_flag = &stop_flag,
	};
	if (is_dual)
		pthread_create(&th1, NULL, cam_worker_thread, &w1);

	uint64_t prev_cpu_total = 0, prev_cpu_idle = 0, last_stats_us = monotonic_us();
	uint64_t stat_seq = 0;
	while (!stop_flag) {
		poll_client_isp_params(cli, cfg);
		uint64_t now_us = monotonic_us();
		if ((now_us - last_stats_us) >= 1000000ULL) {
			double cpu_pct = 0.0, temp_c = 0.0;
			read_board_cpu_temp(&prev_cpu_total, &prev_cpu_idle, &cpu_pct, &temp_c);
			char sjson[192];
			int sn = snprintf(sjson, sizeof(sjson),
					  "{\"cpu_pct\":%.1f,\"temp_c\":%.1f,\"codec\":\"%s\",\"qp\":%d}",
					  cpu_pct, temp_c, cfg->codec_name, cfg->qp);
			if (sn > 0) {
				if (tx_queue_enqueue(&txq, CUBV_MSG_STATS, w0.cam_id, CUBV_FLAG_NONE,
						     stat_seq++, now_us, CUBV_CODEC_JSON, sjson, (uint32_t)sn) < 0)
					stop_flag = 1;
			}
			last_stats_us = now_us;
		}
		struct timespec ts = { .tv_sec = 0, .tv_nsec = 20000000L };
		nanosleep(&ts, NULL);
	}

	tx_queue_wake(&txq);
	if (has_npu)
		npu_async_wake(&npu_ctx);
	pthread_join(th0, NULL);
	if (is_dual)
		pthread_join(th1, NULL);
	if (has_npu) {
		pthread_join(th_npu, NULL);
		npu_async_destroy(&npu_ctx);
	}
	tx_queue_wake(&txq);
	pthread_join(th_tx, NULL);
	tx_queue_destroy(&txq);
	close(cli);
	close(srv);
	return 0;
}
#endif

static void usage(const char *prog)
{
	fprintf(stderr,
		"Usage:\n"
		"  %s --selftest [OUT_FILE|-]\n"
		"  %s --board a7z|a7a|a5e --codec h264|h265 --device /dev/video0 --enc /dev/video4\n"
		"     [--cam-id 0] [--name CSI-R] [--port 5555] [--width 1920 --height 1080 --fps 30]\n"
		"     [--bitrate-kbps 2000] [--gop 30] [--max-frames 0]\n",
		prog, prog);
}

int main(int argc, char **argv)
{
	const char *selftest_out = NULL;
	bool do_selftest = false;
	bool do_bench_local = false;
	int bench_frames = 2000;
	struct stream_cfg cfg = {
		.board = "a7z",
		.codec_name = "h264",
		.cam_name = "CSI-R",
		.position = "right",
		.cap_dev = "/dev/video0",
		.cap_dev2 = NULL,
		.enc_dev = "/dev/video6",
		.isp_params_dev = "/dev/video2",
		.isp_params_dev2 = "/dev/video4",
		.sensor_subdev = "/dev/v4l-subdev7",
		.sensor_subdev2 = "/dev/v4l-subdev3",
		.vcm_i2c = "/dev/i2c-3",
		.vcm_i2c2 = "/dev/i2c-4",
		.npu_model = NULL,
		.detect_cpu = false,
		.cam_id = 0,
		.port = 5555,
		.width = 1920,
		.height = 1080,
		.fps = 30,
		.bitrate_kbps = 2000,
		.gop = 30,
		.qp = 18,
		.max_frames = 0,
	};

	/* Keep unused helper referenced cleanly under -Wall -Wextra -Werror */
	(void)cubv_recv_header;

	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--selftest") == 0) {
			do_selftest = true;
			if (i + 1 < argc && argv[i + 1][0] != '-')
				selftest_out = argv[++i];
		} else if (strcmp(argv[i], "--bench-local") == 0) {
			do_bench_local = true;
			if (i + 1 < argc && argv[i + 1][0] != '-')
				bench_frames = atoi(argv[++i]);
		} else if (strcmp(argv[i], "--board") == 0 && i + 1 < argc) {
			cfg.board = argv[++i];
			if (strcmp(cfg.board, "a5e") == 0) {
				cfg.bitrate_kbps = 1000;
				cfg.cam_name = "CSI-0";
				cfg.position = "center";
			} else if (strcmp(cfg.board, "a7a") == 0) {
				cfg.cam_name = "CSI-0";
				cfg.position = "center";
			}
		} else if (strcmp(argv[i], "--codec") == 0 && i + 1 < argc) {
			cfg.codec_name = argv[++i];
		} else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) {
			cfg.cam_name = argv[++i];
		} else if (strcmp(argv[i], "--cam-id") == 0 && i + 1 < argc) {
			cfg.cam_id = (uint8_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--device") == 0 && i + 1 < argc) {
			cfg.cap_dev = argv[++i];
		} else if (strcmp(argv[i], "--device2") == 0 && i + 1 < argc) {
			cfg.cap_dev2 = argv[++i];
		} else if (strcmp(argv[i], "--enc") == 0 && i + 1 < argc) {
			cfg.enc_dev = argv[++i];
		} else if (strcmp(argv[i], "--isp-params") == 0 && i + 1 < argc) {
			cfg.isp_params_dev = argv[++i];
		} else if (strcmp(argv[i], "--isp-params2") == 0 && i + 1 < argc) {
			cfg.isp_params_dev2 = argv[++i];
		} else if (strcmp(argv[i], "--sensor-subdev") == 0 && i + 1 < argc) {
			cfg.sensor_subdev = argv[++i];
		} else if (strcmp(argv[i], "--sensor-subdev2") == 0 && i + 1 < argc) {
			cfg.sensor_subdev2 = argv[++i];
		} else if (strcmp(argv[i], "--vcm-i2c") == 0 && i + 1 < argc) {
			cfg.vcm_i2c = argv[++i];
		} else if (strcmp(argv[i], "--vcm-i2c2") == 0 && i + 1 < argc) {
			cfg.vcm_i2c2 = argv[++i];
		} else if (strcmp(argv[i], "--npu-model") == 0 && i + 1 < argc) {
			cfg.npu_model = argv[++i];
		} else if (strcmp(argv[i], "--detect-cpu") == 0) {
			cfg.detect_cpu = true;
		} else if (strcmp(argv[i], "--qp") == 0 && i + 1 < argc) {
			cfg.qp = atoi(argv[++i]);
		} else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
			cfg.port = (uint16_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--width") == 0 && i + 1 < argc) {
			cfg.width = (uint32_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--height") == 0 && i + 1 < argc) {
			cfg.height = (uint32_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--fps") == 0 && i + 1 < argc) {
			cfg.fps = (uint32_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--bitrate-kbps") == 0 && i + 1 < argc) {
			cfg.bitrate_kbps = (uint32_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--gop") == 0 && i + 1 < argc) {
			cfg.gop = (uint32_t)atoi(argv[++i]);
		} else if (strcmp(argv[i], "--max-frames") == 0 && i + 1 < argc) {
			cfg.max_frames = atoi(argv[++i]);
		} else {
			usage(argv[0]);
			return 2;
		}
	}

	if (strcmp(cfg.codec_name, "h264") != 0 && strcmp(cfg.codec_name, "h265") != 0 &&
	    strcmp(cfg.codec_name, "nv12") != 0) {
		fprintf(stderr, "ERROR: unsupported --codec %s (expected h264, h265, or nv12)\n",
			cfg.codec_name);
		return 2;
	}

	if (do_selftest)
		return run_selftest(selftest_out, &cfg);
	if (do_bench_local)
		return run_bench_local(bench_frames);

#ifdef VISION_HOST_TEST
	fprintf(stderr,
		"ERROR: compiled with -DVISION_HOST_TEST (capture %s / enc %s disabled on host)\n",
		cfg.cap_dev, cfg.enc_dev);
	return 2;
#else
	return run_board_stream(&cfg);
#endif
}
