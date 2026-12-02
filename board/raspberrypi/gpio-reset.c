// SPDX-License-Identifier: MIT
// BCM GPIO4 (physical pin 7) to GND (pin 6), input with internal pull-up.
#include <errno.h>
#include <fcntl.h>
#include <linux/gpio.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
int main(void) {
    int chip = -1;
    for (int i = 0; i < 16; ++i) {
        char path[40];
        snprintf(path, sizeof(path), "/dev/gpiochip%d", i);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0) continue;
        struct gpiochip_info info = {0};
        if (!ioctl(fd, GPIO_GET_CHIPINFO_IOCTL, &info) &&
            !strcmp(info.label, "pinctrl-bcm2835")) { chip = fd; break; }
        close(fd);
    }
    if (chip < 0) { fprintf(stderr, "BCM2835 GPIO chip unavailable\n"); return 2; }
    struct gpio_v2_line_request req = {0};
    req.offsets[0] = 4;
    req.num_lines = 1;
    strcpy(req.consumer, "factory-reset");
    req.config.flags = GPIO_V2_LINE_FLAG_INPUT | GPIO_V2_LINE_FLAG_BIAS_PULL_UP;
    if (ioctl(chip, GPIO_V2_GET_LINE_IOCTL, &req)) { perror("GPIO input pull-up"); close(chip); return 2; }
    close(chip);
    struct timespec delay = {.tv_nsec = 100000000};
    // Allow bias to settle, then require a continuously asserted button.
    nanosleep(&delay, NULL);
    for (int i = 0; i < 30; ++i) {
        struct gpio_v2_line_values values = {.mask = 1};
        if (ioctl(req.fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &values)) {
            perror("GPIO read"); close(req.fd); return 2;
        }
        if (values.bits & 1) { close(req.fd); return 1; }
        nanosleep(&delay, NULL);
    }
    close(req.fd);
    return 0;
}
