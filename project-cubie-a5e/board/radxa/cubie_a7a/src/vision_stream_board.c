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

#define _POSIX_C_SOURCE 200809L

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#ifndef VISION_HOST_TEST
#include <linux/dma-heap.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#ifndef V4L2_PIX_FMT_HEVC
#define V4L2_PIX_FMT_HEVC v4l2_fourcc('H', 'E', 'V', 'C')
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
	const char *enc_dev;
	uint8_t cam_id;
	uint16_t port;
	uint32_t width;
	uint32_t height;
	uint32_t fps;
	uint32_t bitrate_kbps;
	uint32_t gop;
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
	int n = snprintf(json, sizeof(json),
			 "{\"bitrate_kbps\":%u,\"board\":\"%s\",\"cameras\":[{\"bitrate_kbps\":%u,"
			 "\"cam_id\":%u,\"codec\":\"%s\",\"fps\":%u,\"height\":%u,\"name\":\"%s\","
			 "\"position\":\"%s\",\"width\":%u}],\"codec\":\"%s\",\"mock\":%s,"
			 "\"protocol\":\"CUBV/1\",\"source\":\"%s\"}",
			 cfg->bitrate_kbps, cfg->board, cfg->bitrate_kbps,
			 cfg->cam_id, cfg->codec_name, cfg->fps, cfg->height, cfg->cam_name,
			 cfg->position, cfg->width, cfg->codec_name,
			 (flags & CUBV_FLAG_MOCK_SOURCE) ? "true" : "false", source);

	if (n < 0 || (size_t)n >= sizeof(json))
		return -ENOBUFS;
	return cubv_send_packet(fd, CUBV_MSG_HELLO, CUBV_GLOBAL_CAM, flags,
				0, monotonic_us(), CUBV_CODEC_JSON, json, (uint32_t)n);
}

static int cubv_send_detections(int fd, uint8_t cam_id, uint8_t flags, uint64_t seq,
				uint64_t ts_us, double infer_ms,
				const struct cubv_detection *dets, size_t count)
{
	char json[2048];
	int off = snprintf(json, sizeof(json),
			   "{\"cam_id\":%u,\"detections\":[", cam_id);

	if (off < 0 || (size_t)off >= sizeof(json))
		return -ENOBUFS;
	for (size_t i = 0; i < count; i++) {
		int n = snprintf(json + off, sizeof(json) - (size_t)off,
				 "%s{\"class_id\":%d,\"label\":\"%s\",\"score\":%.4f,"
				 "\"x1\":%.4f,\"x2\":%.4f,\"y1\":%.4f,\"y2\":%.4f}",
				 i > 0 ? "," : "",
				 dets[i].class_id, dets[i].label, dets[i].score,
				 dets[i].x1, dets[i].x2, dets[i].y1, dets[i].y2);
		if (n < 0 || (size_t)(off + n) >= sizeof(json))
			return -ENOBUFS;
		off += n;
	}
	int tail = snprintf(json + off, sizeof(json) - (size_t)off,
			    "],\"infer_ms\":%.2f,\"seq\":%llu,\"timestamp_us\":%llu}",
			    infer_ms, (unsigned long long)seq, (unsigned long long)ts_us);
	if (tail < 0 || (size_t)(off + tail) >= sizeof(json))
		return -ENOBUFS;
	off += tail;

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

#ifndef VISION_HOST_TEST
static int xioctl(int fh, unsigned long request, void *arg)
{
	int r;

	do {
		r = ioctl(fh, request, arg);
	} while (r == -1 && errno == EINTR);
	return r;
}

static int run_board_stream(const struct stream_cfg *cfg)
{
	const bool is_hevc = strcmp(cfg->codec_name, "h265") == 0;
	const uint32_t v4l2_codec = is_hevc ? V4L2_PIX_FMT_HEVC : V4L2_PIX_FMT_H264;
	const uint32_t cubv_codec = is_hevc ? CUBV_CODEC_H265_ANNEXB : CUBV_CODEC_H264_ANNEXB;

	int cap_fd = open(cfg->cap_dev, O_RDWR);
	if (cap_fd < 0) {
		fprintf(stderr, "ERROR: open capture device %s failed: %s\n",
			cfg->cap_dev, strerror(errno));
		return 1;
	}
	int enc_fd = open(cfg->enc_dev, O_RDWR);
	if (enc_fd < 0) {
		fprintf(stderr, "ERROR: open encoder device %s failed: %s\n",
			cfg->enc_dev, strerror(errno));
		close(cap_fd);
		return 1;
	}
	int heap_fd = open("/dev/dma_heap/default_cma_region", O_RDWR);
	if (heap_fd < 0) {
		fprintf(stderr, "ERROR: open /dev/dma_heap/default_cma_region failed: %s\n",
			strerror(errno));
		close(enc_fd);
		close(cap_fd);
		return 1;
	}

	enum { NUM_BUFS = 4 };
	const size_t nv12_size = (size_t)cfg->width * cfg->height * 3 / 2;
	const size_t buf_size = ((nv12_size + 4095u) & ~4095u);
	int buf_fds[NUM_BUFS];

	for (int i = 0; i < NUM_BUFS; i++) {
		struct dma_heap_allocation_data alloc = {
			.len = buf_size,
			.fd_flags = O_RDWR | O_CLOEXEC,
		};
		if (xioctl(heap_fd, DMA_HEAP_IOCTL_ALLOC, &alloc) < 0) {
			perror("DMA_HEAP_IOCTL_ALLOC");
			return 1;
		}
		buf_fds[i] = (int)alloc.fd;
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
		return 1;
	}

	struct v4l2_requestbuffers cap_req = {
		.count = NUM_BUFS,
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
		.memory = V4L2_MEMORY_DMABUF,
	};
	if (xioctl(cap_fd, VIDIOC_REQBUFS, &cap_req) < 0) {
		perror("capture VIDIOC_REQBUFS");
		return 1;
	}

	struct v4l2_format enc_out_fmt = {
		.type = V4L2_BUF_TYPE_VIDEO_OUTPUT,
		.fmt.pix.width = cfg->width,
		.fmt.pix.height = cfg->height,
		.fmt.pix.pixelformat = V4L2_PIX_FMT_NV12,
		.fmt.pix.field = V4L2_FIELD_NONE,
	};
	if (xioctl(enc_fd, VIDIOC_S_FMT, &enc_out_fmt) < 0) {
		perror("encoder out VIDIOC_S_FMT");
		return 1;
	}

	struct v4l2_format enc_cap_fmt = {
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
		.fmt.pix.pixelformat = v4l2_codec,
	};
	if (xioctl(enc_fd, VIDIOC_S_FMT, &enc_cap_fmt) < 0) {
		perror("encoder cap VIDIOC_S_FMT");
		return 1;
	}

	struct v4l2_control ctrl = {
		.id = V4L2_CID_MPEG_VIDEO_BITRATE,
		.value = (int32_t)(cfg->bitrate_kbps * 1000u),
	};
	xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);

	ctrl.id = V4L2_CID_MPEG_VIDEO_GOP_SIZE;
	ctrl.value = (int32_t)cfg->gop;
	xioctl(enc_fd, VIDIOC_S_CTRL, &ctrl);

	struct v4l2_requestbuffers enc_out_req = {
		.count = NUM_BUFS,
		.type = V4L2_BUF_TYPE_VIDEO_OUTPUT,
		.memory = V4L2_MEMORY_DMABUF,
	};
	if (xioctl(enc_fd, VIDIOC_REQBUFS, &enc_out_req) < 0) {
		perror("encoder out VIDIOC_REQBUFS");
		return 1;
	}

	struct v4l2_requestbuffers enc_cap_req = {
		.count = NUM_BUFS,
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
		.memory = V4L2_MEMORY_MMAP,
	};
	if (xioctl(enc_fd, VIDIOC_REQBUFS, &enc_cap_req) < 0) {
		perror("encoder cap VIDIOC_REQBUFS");
		return 1;
	}

	struct {
		void *start;
		size_t length;
	} enc_cap_bufs[NUM_BUFS];

	for (int i = 0; i < NUM_BUFS; i++) {
		struct v4l2_buffer b = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
			.memory = V4L2_MEMORY_MMAP,
			.index = (uint32_t)i,
		};
		if (xioctl(enc_fd, VIDIOC_QUERYBUF, &b) < 0) {
			perror("encoder VIDIOC_QUERYBUF");
			return 1;
		}
		enc_cap_bufs[i].length = b.length;
		enc_cap_bufs[i].start = mmap(NULL, b.length, PROT_READ, MAP_SHARED, enc_fd, b.m.offset);
		if (enc_cap_bufs[i].start == MAP_FAILED) {
			perror("mmap encoder cap");
			return 1;
		}
		if (xioctl(enc_fd, VIDIOC_QBUF, &b) < 0) {
			perror("encoder cap VIDIOC_QBUF");
			return 1;
		}
	}

	for (int i = 0; i < NUM_BUFS; i++) {
		struct v4l2_buffer b = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
			.memory = V4L2_MEMORY_DMABUF,
			.index = (uint32_t)i,
			.m.fd = buf_fds[i],
			.length = (uint32_t)buf_size,
		};
		if (xioctl(cap_fd, VIDIOC_QBUF, &b) < 0) {
			perror("capture init VIDIOC_QBUF");
			return 1;
		}
	}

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
		return 1;
	}
	setsockopt(cli, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));

	int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	if (xioctl(cap_fd, VIDIOC_STREAMON, &type) < 0) {
		perror("capture STREAMON");
		return 1;
	}
	type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
	if (xioctl(enc_fd, VIDIOC_STREAMON, &type) < 0) {
		perror("encoder out STREAMON");
		return 1;
	}
	type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	if (xioctl(enc_fd, VIDIOC_STREAMON, &type) < 0) {
		perror("encoder cap STREAMON");
		return 1;
	}

	if (cubv_send_hello(cli, CUBV_FLAG_NONE, "v4l2-cedrus", cfg) < 0) {
		perror("cubv_send_hello");
		return 1;
	}

	for (uint64_t seq = 0; cfg->max_frames <= 0 || seq < (uint64_t)cfg->max_frames; seq++) {
		struct v4l2_buffer cap_b = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
			.memory = V4L2_MEMORY_DMABUF,
		};
		if (xioctl(cap_fd, VIDIOC_DQBUF, &cap_b) < 0)
			break;

		struct v4l2_buffer enc_out_b = {
			.type = V4L2_BUF_TYPE_VIDEO_OUTPUT,
			.memory = V4L2_MEMORY_DMABUF,
			.index = cap_b.index,
			.m.fd = buf_fds[cap_b.index],
			.length = (uint32_t)buf_size,
			.bytesused = (uint32_t)nv12_size,
			.timestamp = cap_b.timestamp,
		};
		if (xioctl(enc_fd, VIDIOC_QBUF, &enc_out_b) < 0)
			break;

		struct v4l2_buffer enc_cap_b = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
			.memory = V4L2_MEMORY_MMAP,
		};
		if (xioctl(enc_fd, VIDIOC_DQBUF, &enc_cap_b) < 0)
			break;

		uint8_t flags = (enc_cap_b.flags & V4L2_BUF_FLAG_KEYFRAME) ? CUBV_FLAG_KEYFRAME : 0;
		uint64_t ts_us = monotonic_us();
		int rc = cubv_send_packet(cli, CUBV_MSG_VIDEO_FRAME, cfg->cam_id, flags, seq, ts_us,
					  cubv_codec,
					  enc_cap_bufs[enc_cap_b.index].start,
					  enc_cap_b.bytesused);

		xioctl(enc_fd, VIDIOC_QBUF, &enc_cap_b);
		xioctl(enc_fd, VIDIOC_DQBUF, &enc_out_b);
		cap_b.m.fd = buf_fds[cap_b.index];
		cap_b.length = (uint32_t)buf_size;
		xioctl(cap_fd, VIDIOC_QBUF, &cap_b);
		if (rc < 0)
			break;
	}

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
	struct stream_cfg cfg = {
		.board = "a7z",
		.codec_name = "h264",
		.cam_name = "CSI-R",
		.position = "right",
		.cap_dev = "/dev/video0",
		.enc_dev = "/dev/video4",
		.cam_id = 0,
		.port = 5555,
		.width = 1920,
		.height = 1080,
		.fps = 30,
		.bitrate_kbps = 2000,
		.gop = 30,
		.max_frames = 0,
	};

	/* Keep unused helper referenced cleanly under -Wall -Wextra -Werror */
	(void)cubv_recv_header;

	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--selftest") == 0) {
			do_selftest = true;
			if (i + 1 < argc && argv[i + 1][0] != '-')
				selftest_out = argv[++i];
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
		} else if (strcmp(argv[i], "--enc") == 0 && i + 1 < argc) {
			cfg.enc_dev = argv[++i];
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

	if (strcmp(cfg.codec_name, "h264") != 0 && strcmp(cfg.codec_name, "h265") != 0) {
		fprintf(stderr, "ERROR: unsupported --codec %s (expected h264 or h265)\n",
			cfg.codec_name);
		return 2;
	}

	if (do_selftest)
		return run_selftest(selftest_out, &cfg);

#ifdef VISION_HOST_TEST
	fprintf(stderr,
		"ERROR: compiled with -DVISION_HOST_TEST (capture %s / enc %s disabled on host)\n",
		cfg.cap_dev, cfg.enc_dev);
	return 2;
#else
	return run_board_stream(&cfg);
#endif
}
