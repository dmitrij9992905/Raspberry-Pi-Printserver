IPP_USB_VERSION = 0.9.34
IPP_USB_SITE = $(call github,OpenPrinting,ipp-usb,$(IPP_USB_VERSION))
IPP_USB_GOMOD = github.com/OpenPrinting/ipp-usb
IPP_USB_LICENSE = BSD-2-Clause
IPP_USB_LICENSE_FILES = LICENSE
IPP_USB_DEPENDENCIES = libusb avahi host-pkgconf host-go
IPP_USB_LDFLAGS = -s -w
IPP_USB_TAGS = nethttpomithttp2

define IPP_USB_INSTALL_TEXT_COMPAT
    cp $(IPP_USB_PKGDIR)/ipptext.go $(@D)/ipptext.go
endef
IPP_USB_POST_PATCH_HOOKS += IPP_USB_INSTALL_TEXT_COMPAT

define IPP_USB_INSTALL_TARGET_CMDS
    $(INSTALL) -D -m 0755 $(@D)/bin/ipp-usb $(TARGET_DIR)/usr/sbin/ipp-usb
    mkdir -p $(TARGET_DIR)/usr/share/ipp-usb/quirks
    cp -a $(@D)/ipp-usb-quirks/. $(TARGET_DIR)/usr/share/ipp-usb/quirks/
endef
define IPP_USB_BUILD_CMDS
    cd $(@D) && $(HOST_GO_TARGET_ENV) $(GO_BIN) build -mod=vendor -trimpath \
        -tags nethttpomithttp2 -ldflags '-s -w' -o bin/ipp-usb .
endef
$(eval $(generic-package))
