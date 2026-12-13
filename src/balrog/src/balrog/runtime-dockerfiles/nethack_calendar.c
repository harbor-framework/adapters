#define _GNU_SOURCE
#include <dlfcn.h>
#include <limits.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* NLE loads a private copy of libnethack for each game, sometimes through
 * /proc/self/fd. Only that library should see the frozen game calendar. */
static int is_game_library(void *address) {
    Dl_info info;
    if (!dladdr(address, &info) || !info.dli_fname) return 0;
    const char *name = info.dli_fname;
    char target[PATH_MAX];
    if (strncmp(name, "/proc/self/fd/", 14) == 0) {
        ssize_t n = readlink(name, target, sizeof(target) - 1);
        if (n <= 0) return 0;
        target[n] = '\0';
        name = target;
    }
    return strcmp(name, "/memfd:nle.so (deleted)") == 0 || strstr(name, "libnethack.so") != NULL;
}

struct tm *localtime(const time_t *value) {
    struct tm *(*system_localtime)(const time_t *) = dlsym(RTLD_NEXT, "localtime");
    const time_t reference = 1795348800; /* 2026-11-22 12:00 UTC */
    return system_localtime(is_game_library(__builtin_return_address(0)) ? &reference : value);
}
