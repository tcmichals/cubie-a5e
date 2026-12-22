################################################################################
#
# vision-stream
#
################################################################################

VISION_STREAM_VERSION = 1.1
VISION_STREAM_SITE = $(BR2_EXTERNAL_CUBIE_A5E_PATH)/board/radxa/cubie_a7a/src
VISION_STREAM_SITE_METHOD = local
VISION_STREAM_LICENSE = GPL-2.0-or-later
VISION_STREAM_DEPENDENCIES = boost
VISION_STREAM_INSTALL_TARGET = YES

define VISION_STREAM_BUILD_CMDS
	$(TARGET_CXX) $(TARGET_CXXFLAGS) -std=c++20 -O2 -Wall -Wextra -pthread \
		$(@D)/vision_stream_board.cpp -o $(@D)/vision-stream-board -ldl
	$(TARGET_CC) $(TARGET_CFLAGS) -std=c11 -O2 -Wall -Wextra -pthread \
		$(@D)/vision_stream_board.c -o $(@D)/vision-stream-board-legacy -ldl
	$(TARGET_CC) $(TARGET_CFLAGS) -O2 -Wall -Wextra \
		$(@D)/cam_check.c -o $(@D)/cam_check
	$(TARGET_CC) $(TARGET_CFLAGS) -O2 -Wall -Wextra \
		$(@D)/csi_enc_zerocopy.c -o $(@D)/csi-enc-zerocopy
endef

define VISION_STREAM_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/vision-stream-board $(TARGET_DIR)/usr/bin/vision-stream-board
	$(INSTALL) -D -m 0755 $(@D)/vision-stream-board-legacy $(TARGET_DIR)/usr/bin/vision-stream-board-legacy
	$(INSTALL) -D -m 0755 $(@D)/cam_check $(TARGET_DIR)/usr/bin/cam_check
	$(INSTALL) -D -m 0755 $(@D)/csi-enc-zerocopy $(TARGET_DIR)/usr/bin/csi-enc-zerocopy
	$(INSTALL) -D -m 0644 $(BR2_EXTERNAL_CUBIE_A5E_PATH)/../tools/vision_demo/protocol.py \
		$(TARGET_DIR)/usr/share/vision-stream/protocol.py
	$(INSTALL) -D -m 0755 $(BR2_EXTERNAL_CUBIE_A5E_PATH)/../tools/vision_demo/board_streamer.py \
		$(TARGET_DIR)/usr/share/vision-stream/board_streamer.py
	ln -sf /usr/share/vision-stream/board_streamer.py $(TARGET_DIR)/usr/bin/vision-stream-py
endef

$(eval $(generic-package))
