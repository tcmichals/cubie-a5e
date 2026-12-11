// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * cam_check.c - stream N frames from a V4L2 capture node and check them
 *
 * Usage:
 *   cam_check -d /dev/videoN -f FOURCC -w W -h H -n FRAMES [-b BUFS]
 *             [-t TIMEOUT_MS] [-o dump_prefix] [--dump-every K] [--skip S]
 *             [--quality]
 *
 * MMAP streaming (single- or multi-planar, VIDIOC_QUERYCAP decides). Every
 * wait for a frame goes through poll() with TIMEOUT_MS, so the tool never
 * blocks forever. At the end it prints ONE JSON object on stdout:
 *
 *   frames requested/received; sequence gaps (count, frames missed, first
 *   gap), duplicate/out-of-order sequence numbers; timestamp intervals
 *   (mean/min/max/median/p95 and how many lie outside +-5 % of the median,
 *   the first S intervals are skipped with --skip); buffers whose bytesused
 *   is below the sizeimage the driver reported; frames flagged
 *   V4L2_BUF_FLAG_ERROR; constant frames (all bytes equal; for NV12/NV21 a
 *   constant Y plane); per-plane mean of the first and the last frame;
 *   how long the tool held a dequeued buffer before queueing it again
 *   (user_hold: max and index); errors with the stage they happened in.
 *
 * The buffers are MMAP DMA memory, uncached on non-coherent devices. A byte
 * loop over a whole frame in the capture loop (the frame-0 mean, before
 * 2026-12-10) held a buffer for up to ~400 ms on the A7Z: the driver ran out
 * of queued buffers, wrote frames over the last one and the run showed a
 * sequence gap at frame 3. Frame 0 is now copied (memcpy, wide loads) and
 * averaged after the stream; user_hold tells whether a gap came from the tool.
 * The last frame is averaged in place after STREAMOFF: averaged before it,
 * the stream ran on for the length of the loop with the last buffers only,
 * and the frames the DMA started without a queued buffer (frames_no_buffer,
 * +1 per run, +18 in the dual NV12 run of 2026-12-10) came from the tool.
 *
 * Exit code: 0 = every frame arrived and no gap, duplicate, short, error-
 * flagged, constant frame or interval outlier; 1 = a check failed;
 * 2 = setup error, timeout or signal.
 *
 * -o PREFIX writes the raw planes of frame 0, the last frame and (with
 * --dump-every K) every K-th frame to PREFIX-<index>.raw for host-side
 * analysis. Dumping reads uncached DMA memory and writes a file inside the
 * capture loop: it can perturb timing, so runs that measure timing should
 * not dump.
 *
 * --quality (NV12/NV21/NV12M/NV21M only) adds measurements, no checks: the
 * Y, U and V means of the last frame (BT.601 full range is the ISP output;
 * the host turns them into R/G and B/G), and the temporal noise of the last
 * two frames: mean and standard deviation of (last - previous) per channel
 * Y, U, V. On a static scene the noise of one frame is diff_std / sqrt(2).
 * The previous frame is copied (memcpy) when it is dequeued, as frame 0.
 *
 * What it does not check: pixel content beyond "constant" (no test-pattern
 * compare, no colour or image quality), and it uses MMAP only (no DMABUF).
 *
 * Only libc and the kernel UAPI headers; build with
 *   aarch64-buildroot-linux-gnu-gcc -O2 -Wall -Wextra -o cam_check cam_check.c
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define CAM_CHECK_VERSION	1
#define MAX_BUFS		32
#define MAX_ERRS		16
#define MAX_DUMPS		64
#define MAX_REGIONS		VIDEO_MAX_PLANES

struct plane_map {
	unsigned char *addr;
	size_t len;
};

struct cam_buf {
	struct plane_map p[VIDEO_MAX_PLANES];
};

struct cam_err {
	char stage[24];
	char msg[200];
};

struct opts {
	const char *dev;
	const char *fourcc_str;
	uint32_t fourcc;
	unsigned int width, height, frames, bufs, timeout_ms;
	const char *dump_prefix;
	unsigned int dump_every;
	unsigned int skip;
	int quality;
};

static struct cam_err errs[MAX_ERRS];
static unsigned int n_errs;
static int fatal;			/* setup error, timeout or signal */
static volatile sig_atomic_t stop_req;
static char dumps[MAX_DUMPS][256];
static unsigned int n_dumps;

static void add_err(int is_fatal, const char *stage, const char *fmt, ...)
{
	va_list ap;

	if (is_fatal)
		fatal = 1;
	if (n_errs >= MAX_ERRS)
		return;
	snprintf(errs[n_errs].stage, sizeof(errs[n_errs].stage), "%s", stage);
	va_start(ap, fmt);
	vsnprintf(errs[n_errs].msg, sizeof(errs[n_errs].msg), fmt, ap);
	va_end(ap);
	n_errs++;
}

static int xioctl(int fd, unsigned long req, void *arg)
{
	int r;

	do {
		r = ioctl(fd, req, arg);
	} while (r == -1 && errno == EINTR && !stop_req);
	return r;
}

static void on_signal(int sig)
{
	(void)sig;
	stop_req = 1;
}

static int64_t mono_us(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (int64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

static int64_t mono_ms(void)
{
	return mono_us() / 1000;
}

/* ---- JSON output ------------------------------------------------------- */

static void json_str(const char *s)
{
	putchar('"');
	for (; s && *s; s++) {
		unsigned char c = (unsigned char)*s;

		if (c == '"' || c == '\\')
			printf("\\%c", c);
		else if (c < 0x20)
			printf("\\u%04x", c);
		else
			putchar(c);
	}
	putchar('"');
}

static void fourcc_to_str(uint32_t f, char out[5])
{
	for (int i = 0; i < 4; i++) {
		char c = (char)((f >> (8 * i)) & 0xff);

		out[i] = (c >= 0x20 && c < 0x7f) ? c : '?';
	}
	out[4] = 0;
}

/* ---- format helpers ---------------------------------------------------- */

static int fourcc_is_u16(uint32_t f)
{
	switch (f) {
	case V4L2_PIX_FMT_SRGGB10: case V4L2_PIX_FMT_SBGGR10:
	case V4L2_PIX_FMT_SGBRG10: case V4L2_PIX_FMT_SGRBG10:
	case V4L2_PIX_FMT_SRGGB12: case V4L2_PIX_FMT_SBGGR12:
	case V4L2_PIX_FMT_SGBRG12: case V4L2_PIX_FMT_SGRBG12:
	case V4L2_PIX_FMT_SRGGB16: case V4L2_PIX_FMT_SBGGR16:
	case V4L2_PIX_FMT_SGBRG16: case V4L2_PIX_FMT_SGRBG16:
	case V4L2_PIX_FMT_Y10: case V4L2_PIX_FMT_Y12: case V4L2_PIX_FMT_Y16:
		return 1;
	default:
		return 0;
	}
}

static int fourcc_is_nv_semiplanar(uint32_t f)
{
	return f == V4L2_PIX_FMT_NV12 || f == V4L2_PIX_FMT_NV21 ||
	       f == V4L2_PIX_FMT_NV16 || f == V4L2_PIX_FMT_NV61;
}

struct region {
	const unsigned char *p;
	size_t len;
};

struct frame_layout {
	int mplane;
	unsigned int num_planes;
	uint32_t fourcc;
	unsigned int height;
	uint32_t bpl[VIDEO_MAX_PLANES];
	uint32_t sizeimage[VIDEO_MAX_PLANES];
};

/*
 * Split one dequeued frame into the regions that are checked and averaged:
 * NV12-style single-planar buffers give Y and UV, multi-planar buffers give
 * one region per plane, everything else one region.
 */
static unsigned int frame_regions(const struct frame_layout *L,
				  const struct cam_buf *b,
				  const uint32_t *used, struct region *r)
{
	unsigned int n = 0;

	if (L->mplane) {
		for (unsigned int i = 0; i < L->num_planes && n < MAX_REGIONS; i++) {
			size_t len = used[i] < b->p[i].len ? used[i] : b->p[i].len;

			r[n].p = b->p[i].addr;
			r[n].len = len;
			n++;
		}
		return n;
	}

	size_t total = used[0] < b->p[0].len ? used[0] : b->p[0].len;

	if (fourcc_is_nv_semiplanar(L->fourcc)) {
		size_t y = (size_t)L->bpl[0] * L->height;

		if (y > total)
			y = total;
		r[0].p = b->p[0].addr;
		r[0].len = y;
		r[1].p = b->p[0].addr + y;
		r[1].len = total - y;
		return 2;
	}
	r[0].p = b->p[0].addr;
	r[0].len = total;
	return 1;
}

static int region_constant(const struct region *r)
{
	if (r->len == 0)
		return 1;
	if (r->len == 1)
		return 1;
	if (r->p[0] != r->p[r->len - 1])
		return 0;
	/* memcmp stops at the first difference: cheap for a real image */
	return memcmp(r->p, r->p + 1, r->len - 1) == 0;
}

static double region_mean(const struct region *r, int u16)
{
	uint64_t sum = 0;
	size_t n;

	if (u16) {
		n = r->len / 2;
		for (size_t i = 0; i < n; i++)
			sum += (uint16_t)(r->p[2 * i] | (r->p[2 * i + 1] << 8));
	} else {
		n = r->len;
		for (size_t i = 0; i < n; i++)
			sum += r->p[i];
	}
	return n ? (double)sum / (double)n : 0.0;
}

static int cmp_i64(const void *a, const void *b)
{
	int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;

	return (x > y) - (x < y);
}

static void dump_frame(const struct opts *o, unsigned int idx,
		       const struct region *r, unsigned int nr)
{
	char path[256];
	FILE *f;

	snprintf(path, sizeof(path), "%s-%u.raw", o->dump_prefix, idx);
	f = fopen(path, "wb");
	if (!f) {
		add_err(0, "dump", "fopen %s: %s", path, strerror(errno));
		return;
	}
	for (unsigned int i = 0; i < nr; i++) {
		if (r[i].len && fwrite(r[i].p, 1, r[i].len, f) != r[i].len) {
			add_err(0, "dump", "write %s: %s", path, strerror(errno));
			break;
		}
	}
	fclose(f);
	if (n_dumps < MAX_DUMPS)
		snprintf(dumps[n_dumps++], sizeof(dumps[0]), "%s", path);
}

/* ---- --quality: NV12 colour means and temporal noise --------------------- */

static int fourcc_is_nv12(uint32_t f)
{
	return f == V4L2_PIX_FMT_NV12 || f == V4L2_PIX_FMT_NV21 ||
	       f == V4L2_PIX_FMT_NV12M || f == V4L2_PIX_FMT_NV21M;
}

static int fourcc_is_nv21(uint32_t f)
{
	return f == V4L2_PIX_FMT_NV21 || f == V4L2_PIX_FMT_NV21M;
}

/* Square root without libm (the bench builds with plain gcc, no -lm) */
static double sqrt_d(double v)
{
	double x = v > 1.0 ? v : 1.0;

	if (v <= 0.0)
		return 0.0;
	for (int i = 0; i < 64; i++)
		x = 0.5 * (x + v / x);
	return x;
}

/* Rows that fit in a region of len bytes with this stride, at most h */
static unsigned int fit_rows(const struct region *r, uint32_t stride, unsigned int h)
{
	size_t n = stride ? r->len / stride : 0;

	return n < h ? (unsigned int)n : h;
}

/*
 * Per channel Y, U, V of an NV12/NV21 frame (Y region, interleaved CbCr
 * region): the mean of 'a' when b is NULL, else the mean and standard
 * deviation of a - b. Only the visible width is counted, not the padding.
 */
static void nv12_stats(const struct region *a, const struct region *b,
		       unsigned int w, unsigned int h, uint32_t sy, uint32_t suv,
		       int nv21, double mean[3], double sd[3])
{
	int64_t sum[3] = { 0 }, sq[3] = { 0 }, n[3] = { 0 };
	unsigned int ry = fit_rows(&a[0], sy, h), ruv = fit_rows(&a[1], suv, h / 2);

	if (b) {
		unsigned int ry2 = fit_rows(&b[0], sy, h), ruv2 = fit_rows(&b[1], suv, h / 2);

		ry = ry < ry2 ? ry : ry2;
		ruv = ruv < ruv2 ? ruv : ruv2;
	}
	for (unsigned int y = 0; y < ry; y++) {
		const unsigned char *pa = a[0].p + (size_t)y * sy;
		const unsigned char *pb = b ? b[0].p + (size_t)y * sy : NULL;

		for (unsigned int x = 0; x < w; x++) {
			int v = pb ? (int)pa[x] - (int)pb[x] : pa[x];

			sum[0] += v;
			sq[0] += (int64_t)v * v;
		}
		n[0] += w;
	}
	for (unsigned int y = 0; y < ruv; y++) {
		const unsigned char *pa = a[1].p + (size_t)y * suv;
		const unsigned char *pb = b ? b[1].p + (size_t)y * suv : NULL;

		for (unsigned int x = 0; x + 1 < w; x += 2) {
			for (int c = 0; c < 2; c++) {
				int ch = 1 + (nv21 ? 1 - c : c);
				int v = pb ? (int)pa[x + c] - (int)pb[x + c] : pa[x + c];

				sum[ch] += v;
				sq[ch] += (int64_t)v * v;
				n[ch]++;
			}
		}
	}
	for (int c = 0; c < 3; c++) {
		double m = n[c] ? (double)sum[c] / (double)n[c] : 0.0;
		double var = n[c] ? (double)sq[c] / (double)n[c] - m * m : 0.0;

		mean[c] = m;
		sd[c] = sqrt_d(var);
	}
}

/* ---- options ----------------------------------------------------------- */

static void usage(FILE *f)
{
	fprintf(f,
		"usage: cam_check -d /dev/videoN -f FOURCC -w W -h H -n FRAMES [-b BUFS]\n"
		"                 [-t TIMEOUT_MS] [-o dump_prefix] [--dump-every K] [--skip S]\n"
		"  -f   V4L2 fourcc, e.g. NV12, RG10, GB10\n"
		"  -b   MMAP buffers (default 4)\n"
		"  -t   poll timeout per frame in ms (default 2000)\n"
		"  -o   dump frame 0, the last frame and every K-th frame to PREFIX-<n>.raw\n"
		"  --skip S  leave the first S frame intervals out of the timing statistics\n"
		"  --quality NV12: Y/U/V means of the last frame, temporal noise of the last two\n"
		"exit: 0 all checks pass, 1 a check failed, 2 setup error/timeout\n");
}

static int parse_uint(const char *s, unsigned int *out)
{
	char *end;
	unsigned long v;

	errno = 0;
	v = strtoul(s, &end, 0);
	if (errno || !*s || *end || v > 0x7fffffffUL)
		return -1;
	*out = (unsigned int)v;
	return 0;
}

static int parse_opts(int argc, char **argv, struct opts *o)
{
	static const struct option lo[] = {
		{ "dump-every", required_argument, NULL, 'E' },
		{ "skip", required_argument, NULL, 'S' },
		{ "quality", no_argument, NULL, 'Q' },
		{ "help", no_argument, NULL, 'H' },
		{ NULL, 0, NULL, 0 },
	};
	int c;

	memset(o, 0, sizeof(*o));
	o->bufs = 4;
	o->timeout_ms = 2000;

	while ((c = getopt_long(argc, argv, "d:f:w:h:n:b:t:o:", lo, NULL)) != -1) {
		int bad = 0;

		switch (c) {
		case 'd': o->dev = optarg; break;
		case 'f': o->fourcc_str = optarg; break;
		case 'w': bad = parse_uint(optarg, &o->width); break;
		case 'h': bad = parse_uint(optarg, &o->height); break;
		case 'n': bad = parse_uint(optarg, &o->frames); break;
		case 'b': bad = parse_uint(optarg, &o->bufs); break;
		case 't': bad = parse_uint(optarg, &o->timeout_ms); break;
		case 'o': o->dump_prefix = optarg; break;
		case 'E': bad = parse_uint(optarg, &o->dump_every); break;
		case 'S': bad = parse_uint(optarg, &o->skip); break;
		case 'Q': o->quality = 1; break;
		case 'H': usage(stdout); exit(0);
		default: return -1;
		}
		if (bad) {
			add_err(1, "args", "bad value for -%c: %s", c, optarg);
			return -1;
		}
	}
	if (!o->dev || !o->fourcc_str || !o->width || !o->height || !o->frames) {
		add_err(1, "args", "-d, -f, -w, -h and -n are required");
		return -1;
	}
	if (strlen(o->fourcc_str) != 4) {
		add_err(1, "args", "fourcc must be 4 characters: %s", o->fourcc_str);
		return -1;
	}
	if (o->bufs < 2 || o->bufs > MAX_BUFS) {
		add_err(1, "args", "-b must be 2..%d", MAX_BUFS);
		return -1;
	}
	if (!o->timeout_ms)
		o->timeout_ms = 1;
	o->fourcc = v4l2_fourcc(o->fourcc_str[0], o->fourcc_str[1],
				o->fourcc_str[2], o->fourcc_str[3]);
	return 0;
}

/* ---- main -------------------------------------------------------------- */

struct results {
	char driver[32], card[64], bus_info[64];
	unsigned int buffers;
	unsigned int received;
	int64_t first_seq, last_seq;
	unsigned int gaps, missed, dup_reorder;
	int have_first_gap;
	unsigned int first_gap_index;
	int64_t first_gap_prev, first_gap_seq;
	unsigned int short_frames;
	int first_short_index;
	unsigned int error_flag_frames;
	unsigned int constant_frames;
	int first_constant_index;
	unsigned int n_means_first, n_means_last;
	double mean_first[MAX_REGIONS], mean_last[MAX_REGIONS];
	int64_t *ts_us;
	/* DQBUF return to QBUF, per frame that was queued again */
	int64_t hold_max_us;
	int hold_max_index;
	/* --quality */
	int have_quality;
	int64_t q_prev_seq, q_last_seq;
	double q_mean[3], q_diff_mean[3], q_diff_std[3];
};

/* Prints the JSON report; returns 1 when every check passed. */
static int print_json(const struct opts *o, const struct frame_layout *L,
		      const struct results *R)
{
	char fcc[5], got[5];
	unsigned int n_int = 0, outliers = 0;
	int64_t *iv = NULL, *sorted = NULL;
	double mean = 0;
	int64_t mn = 0, mx = 0, med = 0, p95 = 0;
	double fps = 0;
	int checks_ok;

	fourcc_to_str(o->fourcc, fcc);
	fourcc_to_str(L->fourcc, got);

	if (R->received > o->skip + 1) {
		n_int = R->received - 1 - o->skip;
		iv = calloc(n_int, sizeof(*iv));
		sorted = calloc(n_int, sizeof(*sorted));
	}
	if (iv && sorted) {
		int64_t sum = 0;

		for (unsigned int k = 0; k < n_int; k++) {
			unsigned int j = k + o->skip;

			iv[k] = R->ts_us[j + 1] - R->ts_us[j];
			sorted[k] = iv[k];
			sum += iv[k];
		}
		qsort(sorted, n_int, sizeof(*sorted), cmp_i64);
		mn = sorted[0];
		mx = sorted[n_int - 1];
		med = n_int % 2 ? sorted[n_int / 2] :
		      (sorted[n_int / 2 - 1] + sorted[n_int / 2]) / 2;
		{
			unsigned int pi = (unsigned int)((95 * (uint64_t)n_int + 99) / 100);

			p95 = sorted[pi ? pi - 1 : 0];
		}
		mean = (double)sum / n_int;
		for (unsigned int k = 0; k < n_int; k++) {
			int64_t d = iv[k] - med;

			if (d < 0)
				d = -d;
			if ((double)d > 0.05 * (double)med)
				outliers++;
		}
		{
			int64_t span = R->ts_us[R->received - 1] - R->ts_us[o->skip];

			fps = span > 0 ? (double)n_int * 1e6 / (double)span : 0;
		}
	} else {
		n_int = 0;
	}

	checks_ok = !fatal && R->received == o->frames && R->gaps == 0 &&
		    R->dup_reorder == 0 && R->short_frames == 0 &&
		    R->constant_frames == 0 && R->error_flag_frames == 0 &&
		    outliers == 0;

	printf("{\"tool\":\"cam_check\",\"version\":%d,", CAM_CHECK_VERSION);
	printf("\"device\":"); json_str(o->dev);
	printf(",\"driver\":"); json_str(R->driver);
	printf(",\"card\":"); json_str(R->card);
	printf(",\"bus_info\":"); json_str(R->bus_info);
	printf(",\"mplane\":%s", L->mplane ? "true" : "false");
	printf(",\"fourcc_requested\":"); json_str(fcc);
	printf(",\"fourcc\":"); json_str(got);
	printf(",\"width\":%u,\"height\":%u", o->width, o->height);
	printf(",\"num_planes\":%u,\"bytesperline\":[", L->num_planes);
	for (unsigned int i = 0; i < L->num_planes; i++)
		printf("%s%u", i ? "," : "", L->bpl[i]);
	printf("],\"sizeimage\":[");
	for (unsigned int i = 0; i < L->num_planes; i++)
		printf("%s%u", i ? "," : "", L->sizeimage[i]);
	printf("],\"buffers\":%u", R->buffers);
	printf(",\"frames_requested\":%u,\"frames_received\":%u", o->frames, R->received);

	printf(",\"sequence\":{");
	if (R->received)
		printf("\"first\":%lld,\"last\":%lld,", (long long)R->first_seq,
		       (long long)R->last_seq);
	else
		printf("\"first\":null,\"last\":null,");
	printf("\"gaps\":%u,\"missed\":%u,\"dup_or_reorder\":%u,\"first_gap\":",
	       R->gaps, R->missed, R->dup_reorder);
	if (R->have_first_gap)
		printf("{\"index\":%u,\"prev\":%lld,\"seq\":%lld}", R->first_gap_index,
		       (long long)R->first_gap_prev, (long long)R->first_gap_seq);
	else
		printf("null");
	printf("}");

	printf(",\"timestamps\":{\"skip\":%u,\"intervals\":%u", o->skip, n_int);
	if (n_int)
		printf(",\"mean_us\":%.1f,\"min_us\":%lld,\"max_us\":%lld,\"median_us\":%lld,"
		       "\"p95_us\":%lld,\"outside_5pct\":%u,\"fps\":%.3f",
		       mean, (long long)mn, (long long)mx, (long long)med,
		       (long long)p95, outliers, fps);
	else
		printf(",\"mean_us\":null,\"min_us\":null,\"max_us\":null,\"median_us\":null,"
		       "\"p95_us\":null,\"outside_5pct\":0,\"fps\":null");
	if (R->received)
		printf(",\"first_us\":%lld,\"last_us\":%lld", (long long)R->ts_us[0],
		       (long long)R->ts_us[R->received - 1]);
	else
		printf(",\"first_us\":null,\"last_us\":null");
	printf("}");

	printf(",\"bytesused\":{\"short\":%u,\"first_short_index\":", R->short_frames);
	if (R->first_short_index >= 0)
		printf("%d}", R->first_short_index);
	else
		printf("null}");
	printf(",\"error_flag_frames\":%u", R->error_flag_frames);
	printf(",\"constant_frames\":%u,\"first_constant_index\":", R->constant_frames);
	if (R->first_constant_index >= 0)
		printf("%d", R->first_constant_index);
	else
		printf("null");

	printf(",\"plane_mean_unit\":\"%s\"", fourcc_is_u16(L->fourcc) ? "u16" : "u8");
	printf(",\"plane_mean_first\":[");
	for (unsigned int i = 0; i < R->n_means_first; i++)
		printf("%s%.3f", i ? "," : "", R->mean_first[i]);
	printf("],\"plane_mean_last\":[");
	for (unsigned int i = 0; i < R->n_means_last; i++)
		printf("%s%.3f", i ? "," : "", R->mean_last[i]);
	printf("]");

	if (R->have_quality)
		printf(",\"quality\":{\"yuv_mean_last\":[%.3f,%.3f,%.3f],"
		       "\"noise_seq\":[%lld,%lld],\"diff_mean\":[%.4f,%.4f,%.4f],"
		       "\"diff_std\":[%.4f,%.4f,%.4f]}",
		       R->q_mean[0], R->q_mean[1], R->q_mean[2],
		       (long long)R->q_prev_seq, (long long)R->q_last_seq,
		       R->q_diff_mean[0], R->q_diff_mean[1], R->q_diff_mean[2],
		       R->q_diff_std[0], R->q_diff_std[1], R->q_diff_std[2]);
	else
		printf(",\"quality\":null");

	printf(",\"user_hold\":{\"max_us\":%lld,\"max_index\":",
	       (long long)R->hold_max_us);
	if (R->hold_max_index >= 0)
		printf("%d}", R->hold_max_index);
	else
		printf("null}");

	printf(",\"dumps\":[");
	for (unsigned int i = 0; i < n_dumps; i++) {
		if (i)
			putchar(',');
		json_str(dumps[i]);
	}
	printf("],\"errors\":[");
	for (unsigned int i = 0; i < n_errs; i++) {
		printf("%s{\"stage\":", i ? "," : "");
		json_str(errs[i].stage);
		printf(",\"msg\":");
		json_str(errs[i].msg);
		printf("}");
	}
	printf("],\"result\":\"%s\"}\n", fatal ? "error" : (checks_ok ? "pass" : "fail"));
	fflush(stdout);

	free(iv);
	free(sorted);
	return checks_ok;
}

int main(int argc, char **argv)
{
	struct opts o;
	struct frame_layout L;
	struct results R;
	struct cam_buf bufs[MAX_BUFS];
	struct v4l2_capability cap;
	struct v4l2_format fmt;
	struct v4l2_requestbuffers req;
	struct sigaction sa;
	enum v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	int fd = -1, streaming = 0, ok;
	unsigned char *first_copy = NULL;
	struct region first_rg[MAX_REGIONS];
	unsigned int n_first_rg = 0;
	struct region last_rg[MAX_REGIONS];
	unsigned int n_last_rg = 0;
	unsigned char *prev_copy = NULL;	/* --quality: frame n - 2 */
	struct region prev_rg[MAX_REGIONS];
	unsigned int n_prev_rg = 0;
	unsigned int nbufs = 0;
	uint32_t caps;

	memset(&L, 0, sizeof(L));
	memset(&R, 0, sizeof(R));
	memset(bufs, 0, sizeof(bufs));
	R.first_short_index = -1;
	R.first_constant_index = -1;
	R.hold_max_index = -1;

	if (parse_opts(argc, argv, &o) < 0) {
		usage(stderr);
		if (!n_errs)
			add_err(1, "args", "bad command line");
		o.dev = o.dev ? o.dev : "";
		o.fourcc = 0;
		print_json(&o, &L, &R);
		return 2;
	}

	memset(&sa, 0, sizeof(sa));
	sa.sa_handler = on_signal;
	sigaction(SIGINT, &sa, NULL);
	sigaction(SIGTERM, &sa, NULL);

	R.ts_us = calloc(o.frames, sizeof(*R.ts_us));
	if (!R.ts_us) {
		add_err(1, "alloc", "no memory for %u timestamps", o.frames);
		goto out;
	}

	fd = open(o.dev, O_RDWR | O_NONBLOCK);
	if (fd < 0) {
		add_err(1, "open", "%s: %s", o.dev, strerror(errno));
		goto out;
	}

	memset(&cap, 0, sizeof(cap));
	if (xioctl(fd, VIDIOC_QUERYCAP, &cap) < 0) {
		add_err(1, "querycap", "%s", strerror(errno));
		goto out;
	}
	snprintf(R.driver, sizeof(R.driver), "%s", (const char *)cap.driver);
	snprintf(R.card, sizeof(R.card), "%s", (const char *)cap.card);
	snprintf(R.bus_info, sizeof(R.bus_info), "%s", (const char *)cap.bus_info);
	caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS) ? cap.device_caps : cap.capabilities;
	if (caps & V4L2_CAP_VIDEO_CAPTURE) {
		L.mplane = 0;
	} else if (caps & V4L2_CAP_VIDEO_CAPTURE_MPLANE) {
		L.mplane = 1;
		type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	} else {
		add_err(1, "querycap", "not a video capture node (caps 0x%08x)", caps);
		goto out;
	}
	if (!(caps & V4L2_CAP_STREAMING)) {
		add_err(1, "querycap", "no streaming I/O (caps 0x%08x)", caps);
		goto out;
	}

	memset(&fmt, 0, sizeof(fmt));
	fmt.type = type;
	if (L.mplane) {
		fmt.fmt.pix_mp.width = o.width;
		fmt.fmt.pix_mp.height = o.height;
		fmt.fmt.pix_mp.pixelformat = o.fourcc;
		fmt.fmt.pix_mp.field = V4L2_FIELD_NONE;
	} else {
		fmt.fmt.pix.width = o.width;
		fmt.fmt.pix.height = o.height;
		fmt.fmt.pix.pixelformat = o.fourcc;
		fmt.fmt.pix.field = V4L2_FIELD_NONE;
	}
	if (xioctl(fd, VIDIOC_S_FMT, &fmt) < 0) {
		add_err(1, "s_fmt", "%s", strerror(errno));
		goto out;
	}
	memset(&fmt, 0, sizeof(fmt));
	fmt.type = type;
	if (xioctl(fd, VIDIOC_G_FMT, &fmt) < 0) {
		add_err(1, "g_fmt", "%s", strerror(errno));
		goto out;
	}
	if (L.mplane) {
		struct v4l2_pix_format_mplane *mp = &fmt.fmt.pix_mp;

		L.fourcc = mp->pixelformat;
		L.height = mp->height;
		L.num_planes = mp->num_planes;
		if (!L.num_planes || L.num_planes > VIDEO_MAX_PLANES) {
			add_err(1, "g_fmt", "driver reports %u planes", L.num_planes);
			goto out;
		}
		for (unsigned int i = 0; i < L.num_planes; i++) {
			L.bpl[i] = mp->plane_fmt[i].bytesperline;
			L.sizeimage[i] = mp->plane_fmt[i].sizeimage;
		}
		if (mp->width != o.width || mp->height != o.height)
			add_err(1, "s_fmt", "driver chose %ux%u, asked %ux%u",
				mp->width, mp->height, o.width, o.height);
	} else {
		L.fourcc = fmt.fmt.pix.pixelformat;
		L.height = fmt.fmt.pix.height;
		L.num_planes = 1;
		L.bpl[0] = fmt.fmt.pix.bytesperline;
		L.sizeimage[0] = fmt.fmt.pix.sizeimage;
		if (fmt.fmt.pix.width != o.width || fmt.fmt.pix.height != o.height)
			add_err(1, "s_fmt", "driver chose %ux%u, asked %ux%u",
				fmt.fmt.pix.width, fmt.fmt.pix.height, o.width, o.height);
	}
	if (L.fourcc != o.fourcc) {
		char got[5];

		fourcc_to_str(L.fourcc, got);
		add_err(1, "s_fmt", "driver chose fourcc %s, asked %s", got, o.fourcc_str);
	}
	if (o.quality && (!fourcc_is_nv12(L.fourcc) || o.frames < 2)) {
		add_err(0, "quality", "--quality needs NV12/NV21 and at least 2 frames");
		o.quality = 0;
	}
	if (fatal)
		goto out;

	memset(&req, 0, sizeof(req));
	req.count = o.bufs;
	req.type = type;
	req.memory = V4L2_MEMORY_MMAP;
	if (xioctl(fd, VIDIOC_REQBUFS, &req) < 0) {
		add_err(1, "reqbufs", "%s", strerror(errno));
		goto out;
	}
	nbufs = req.count < MAX_BUFS ? req.count : MAX_BUFS;
	R.buffers = nbufs;
	if (nbufs < 2) {
		add_err(1, "reqbufs", "driver gave %u buffers", nbufs);
		goto out;
	}

	for (unsigned int i = 0; i < nbufs; i++) {
		struct v4l2_buffer b;
		struct v4l2_plane planes[VIDEO_MAX_PLANES];

		memset(&b, 0, sizeof(b));
		memset(planes, 0, sizeof(planes));
		b.type = type;
		b.memory = V4L2_MEMORY_MMAP;
		b.index = i;
		if (L.mplane) {
			b.m.planes = planes;
			b.length = VIDEO_MAX_PLANES;
		}
		if (xioctl(fd, VIDIOC_QUERYBUF, &b) < 0) {
			add_err(1, "querybuf", "buffer %u: %s", i, strerror(errno));
			goto out;
		}
		for (unsigned int p = 0; p < L.num_planes; p++) {
			size_t len = L.mplane ? planes[p].length : b.length;
			off_t off = L.mplane ? (off_t)planes[p].m.mem_offset : (off_t)b.m.offset;
			void *a = mmap(NULL, len, PROT_READ, MAP_SHARED, fd, off);

			if (a == MAP_FAILED) {
				add_err(1, "mmap", "buffer %u plane %u: %s", i, p, strerror(errno));
				goto out;
			}
			bufs[i].p[p].addr = a;
			bufs[i].p[p].len = len;
		}
		if (xioctl(fd, VIDIOC_QBUF, &b) < 0) {
			add_err(1, "qbuf", "buffer %u: %s", i, strerror(errno));
			goto out;
		}
	}

	if (xioctl(fd, VIDIOC_STREAMON, &type) < 0) {
		add_err(1, "streamon", "%s", strerror(errno));
		goto out;
	}
	streaming = 1;

	while (R.received < o.frames && !stop_req) {
		struct v4l2_buffer b;
		struct v4l2_plane planes[VIDEO_MAX_PLANES];
		struct region rg[MAX_REGIONS];
		uint32_t used[VIDEO_MAX_PLANES];
		unsigned int nr, idx = R.received;
		int64_t deadline = mono_ms() + o.timeout_ms;
		int got = 0;
		int64_t seq, t_dq;

		while (!got && !stop_req) {
			struct pollfd pfd = { .fd = fd, .events = POLLIN };
			int64_t left = deadline - mono_ms();
			int pr;

			if (left <= 0) {
				add_err(1, "dqbuf-timeout", "no frame within %u ms after frame %u",
					o.timeout_ms, idx);
				goto stop;
			}
			pr = poll(&pfd, 1, (int)left);
			if (pr < 0) {
				if (errno == EINTR)
					continue;
				add_err(1, "poll", "%s", strerror(errno));
				goto stop;
			}
			if (pr == 0)
				continue;	/* deadline check above reports it */
			if (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)) {
				add_err(1, "poll", "revents 0x%x at frame %u", pfd.revents, idx);
				goto stop;
			}
			memset(&b, 0, sizeof(b));
			memset(planes, 0, sizeof(planes));
			b.type = type;
			b.memory = V4L2_MEMORY_MMAP;
			if (L.mplane) {
				b.m.planes = planes;
				b.length = VIDEO_MAX_PLANES;
			}
			if (xioctl(fd, VIDIOC_DQBUF, &b) < 0) {
				if (errno == EAGAIN)
					continue;
				add_err(1, "dqbuf", "%s at frame %u", strerror(errno), idx);
				goto stop;
			}
			got = 1;
		}
		if (!got)
			break;
		t_dq = mono_us();
		if (b.index >= nbufs) {
			add_err(1, "dqbuf", "bad buffer index %u", b.index);
			goto stop;
		}

		/* sequence */
		seq = b.sequence;
		if (idx == 0) {
			R.first_seq = seq;
			if (seq != 0) {	/* frames lost before the first one */
				R.gaps++;
				R.missed += (unsigned int)seq;
				R.have_first_gap = 1;
				R.first_gap_index = 0;
				R.first_gap_prev = -1;
				R.first_gap_seq = seq;
			}
		} else if (seq == R.last_seq + 1) {
			/* in order */
		} else if (seq > R.last_seq + 1) {
			R.gaps++;
			R.missed += (unsigned int)(seq - R.last_seq - 1);
			if (!R.have_first_gap) {
				R.have_first_gap = 1;
				R.first_gap_index = idx;
				R.first_gap_prev = R.last_seq;
				R.first_gap_seq = seq;
			}
		} else {
			R.dup_reorder++;
		}
		R.last_seq = seq;
		R.ts_us[idx] = (int64_t)b.timestamp.tv_sec * 1000000 + b.timestamp.tv_usec;

		if (b.flags & V4L2_BUF_FLAG_ERROR)
			R.error_flag_frames++;

		/* bytesused */
		{
			int is_short = 0;

			for (unsigned int p = 0; p < L.num_planes; p++) {
				used[p] = L.mplane ? planes[p].bytesused : b.bytesused;
				if (used[p] < L.sizeimage[p])
					is_short = 1;
			}
			if (is_short) {
				R.short_frames++;
				if (R.first_short_index < 0)
					R.first_short_index = (int)idx;
			}
		}

		nr = frame_regions(&L, &bufs[b.index], used, rg);
		if (region_constant(&rg[0])) {
			R.constant_frames++;
			if (R.first_constant_index < 0)
				R.first_constant_index = (int)idx;
		}
		if (idx == 0) {
			/* averaged from the copy after the stream */
			size_t tot = 0, off = 0;

			for (unsigned int k = 0; k < nr; k++)
				tot += rg[k].len;
			first_copy = malloc(tot ? tot : 1);
			if (first_copy) {
				for (unsigned int k = 0; k < nr; k++) {
					memcpy(first_copy + off, rg[k].p, rg[k].len);
					first_rg[k].p = first_copy + off;
					first_rg[k].len = rg[k].len;
					off += rg[k].len;
				}
				n_first_rg = nr;
			} else {
				add_err(0, "mean", "no memory to copy frame 0");
			}
		}
		if (o.quality && idx == o.frames - 2 && nr >= 2) {
			/* copied like frame 0; compared with the last after the stream */
			size_t tot = rg[0].len + rg[1].len;

			prev_copy = malloc(tot ? tot : 1);
			if (prev_copy) {
				memcpy(prev_copy, rg[0].p, rg[0].len);
				memcpy(prev_copy + rg[0].len, rg[1].p, rg[1].len);
				prev_rg[0].p = prev_copy;
				prev_rg[0].len = rg[0].len;
				prev_rg[1].p = prev_copy + rg[0].len;
				prev_rg[1].len = rg[1].len;
				n_prev_rg = 2;
				R.q_prev_seq = seq;
			} else {
				add_err(0, "quality", "no memory to copy frame %u", idx);
			}
		}
		if (idx == o.frames - 1) {
			/* averaged after STREAMOFF: the buffer stays dequeued */
			for (unsigned int k = 0; k < nr; k++)
				last_rg[k] = rg[k];
			n_last_rg = nr;
		}
		if (o.dump_prefix && (idx == 0 || idx == o.frames - 1 ||
				      (o.dump_every && idx % o.dump_every == 0)))
			dump_frame(&o, idx, rg, nr);

		R.received++;
		if (R.received < o.frames) {
			int64_t hold;

			if (xioctl(fd, VIDIOC_QBUF, &b) < 0) {
				add_err(1, "qbuf", "%s at frame %u", strerror(errno), idx);
				goto stop;
			}
			hold = mono_us() - t_dq;
			if (hold > R.hold_max_us) {
				R.hold_max_us = hold;
				R.hold_max_index = (int)idx;
			}
		}
	}
	if (stop_req)
		add_err(1, "signal", "interrupted after %u frames", R.received);

stop:
	if (streaming && xioctl(fd, VIDIOC_STREAMOFF, &type) < 0)
		add_err(1, "streamoff", "%s", strerror(errno));
	R.n_means_last = n_last_rg;
	for (unsigned int k = 0; k < n_last_rg; k++)
		R.mean_last[k] = region_mean(&last_rg[k], fourcc_is_u16(L.fourcc));
	if (o.quality && n_last_rg >= 2 && n_prev_rg == 2) {
		uint32_t suv = L.mplane ? L.bpl[1] : L.bpl[0];
		double unused[3];

		nv12_stats(last_rg, NULL, o.width, L.height, L.bpl[0], suv,
			   fourcc_is_nv21(L.fourcc), R.q_mean, unused);
		nv12_stats(last_rg, prev_rg, o.width, L.height, L.bpl[0], suv,
			   fourcc_is_nv21(L.fourcc), R.q_diff_mean, R.q_diff_std);
		R.q_last_seq = R.last_seq;
		R.have_quality = 1;
	}
out:
	for (unsigned int i = 0; i < nbufs; i++)
		for (unsigned int p = 0; p < VIDEO_MAX_PLANES; p++)
			if (bufs[i].p[p].addr)
				munmap(bufs[i].p[p].addr, bufs[i].p[p].len);
	if (fd >= 0) {
		if (nbufs) {
			memset(&req, 0, sizeof(req));
			req.type = type;
			req.memory = V4L2_MEMORY_MMAP;
			xioctl(fd, VIDIOC_REQBUFS, &req);
		}
		close(fd);
	}
	if (!L.fourcc)
		L.fourcc = o.fourcc;
	if (first_copy) {
		R.n_means_first = n_first_rg;
		for (unsigned int k = 0; k < n_first_rg; k++)
			R.mean_first[k] = region_mean(&first_rg[k], fourcc_is_u16(L.fourcc));
		free(first_copy);
	}
	free(prev_copy);
	ok = print_json(&o, &L, &R);
	free(R.ts_us);
	if (fatal)
		return 2;
	return ok ? 0 : 1;
}
