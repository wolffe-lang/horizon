/* A disk that does not answer for a while. It is loaded ahead of the C library of a program that knows nothing of it.
 *
 *   SLOW        the file whose opening waits; every other one is opened as it is
 *   SLOW_WHEN   only while there is a file of this name
 *   SLOW_MS     so long */
#ifdef __linux__
#define _GNU_SOURCE
#include <dlfcn.h>
#endif
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static char slow[1024], when[1024];
static int ms;

/* Now, for the program may forget its environment. */
__attribute__((constructor)) static void begin(void) {
    const char *a = getenv("SLOW"), *b = getenv("SLOW_WHEN"), *c = getenv("SLOW_MS");
    if (!a || !b || !c) return;
    snprintf(slow, sizeof slow, "%s", a);
    snprintf(when, sizeof when, "%s", b);
    ms = atoi(c);
}

static void wait_for(const char *path) {
    if (ms && path && !strcmp(path, slow) && !access(when, F_OK)) usleep(ms * 1000);
}

#ifdef __linux__
#define REAL(name) ((__typeof__(&name))dlsym(RTLD_NEXT, #name))
#define AS(name) name
#define INSTEAD(name)
#else
#define REAL(name) name
#define AS(name) my_##name
#define INSTEAD(name) \
    __attribute__((used, section("__DATA,__interpose"))) static const void *const pair_##name[2] = {(void *)my_##name, (void *)name};
#endif

#define OPENS(name)                                     \
    int AS(name)(const char *path, int how, ...) {      \
        mode_t mode = 0;                                \
        if (how & O_CREAT) {                            \
            va_list more;                               \
            va_start(more, how);                        \
            mode = va_arg(more, int);                   \
            va_end(more);                               \
        }                                               \
        wait_for(path);                                 \
        return REAL(name)(path, how, mode);             \
    }                                                   \
    INSTEAD(name)

OPENS(open)
#ifdef __linux__
OPENS(open64)
#endif
