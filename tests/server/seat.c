/* Stands for PAX's devices and its account files before a program that knows nothing of it. It is loaded ahead of the C library.
 *
 *   SEAT        a directory with files for the names below; a name without a file there is not there at all
 *               except that /proc/self/stat is the system's own unless there is a file `stat`
 *   SEAT_SAYS   what is refused, and with which number of the system: display=13,keys=2,mouse=2,hold=16,map=1
 *
 * The files hold the devices' answers, and what is asked of the display is written at the beginning of its file. A device has
 * nothing to read, and waiting for one never ends. Everything else goes to the system as it is. */
#ifdef __linux__
#define _GNU_SOURCE
#include <dlfcn.h>
#include <sys/epoll.h>
#endif
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

enum { DISPLAY, KEYS, MOUSE, HOLD, MAP, KINDS };
static const char *const names[] = {"display", "keys", "mouse", "hold", "map"};
static const char *const led[] = {"/dev/display0", "/dev/keys0", "/dev/mouse0", "/etc/passwd", "/etc/group", "/etc/login.defs", "/proc/self/stat"};
static char seat[600];
static int says[KINDS];

__attribute__((constructor)) static void begin(void) {
    const char *dir = getenv("SEAT"), *what = getenv("SEAT_SAYS");
    if (dir) snprintf(seat, sizeof seat, "%s", dir);
    for (int i = 0; what && i < KINDS; i++) {
        const char *at = strstr(what, names[i]);
        if (at) says[i] = atoi(at + strlen(names[i]) + 1);
    }
}

/* The path to open instead, or NULL when the name is refused; errno says why. */
static const char *lead(const char *path, char *room, size_t size) {
    for (int i = 0; *seat && path && i < 7; i++) {
        if (strcmp(path, led[i])) continue;
        if (i < 3 && says[i]) {
            errno = says[i];
            return NULL;
        }
        snprintf(room, size, "%s/%s", seat, strrchr(path, '/') + 1);
        if (i == 6 && access(room, F_OK)) return path;
        return room;
    }
    return path;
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

/* Which device an open file is, or -1. The program may have doubled the descriptor, so the file itself is compared. */
static int kind(int fd) {
    char room[700];
    struct stat a, b;
    int before = errno, got = -1;
    for (int i = 0; *seat && i < 3 && got < 0; i++) {
        snprintf(room, sizeof room, "%s/%s", seat, strrchr(led[i], '/') + 1);
        if (!REAL(fstat)(fd, &a) && !stat(room, &b) && a.st_dev == b.st_dev && a.st_ino == b.st_ino) got = i;
    }
    errno = before;
    return got;
}

/* The number to refuse a write with, or 0. Whoever takes the screen must be the session's user by then, so root may not. */
static int no_hold(int fd, const void *what, size_t n) {
    unsigned head[2];
    int number = says[HOLD] ? says[HOLD] : geteuid() == 0 ? EPERM : 0;
    if (!number || n < 32 || kind(fd) != DISPLAY) return 0;
    memcpy(head, what, 8);
    return head[0] == 0x31595044 && head[1] == 1 ? number : 0;
}

#define OPENS(name)                                                  \
    int AS(name)(const char *path, int flags, ...) {                 \
        char room[700];                                              \
        va_list more;                                                \
        va_start(more, flags);                                       \
        int mode = flags & O_CREAT ? va_arg(more, int) : 0;          \
        va_end(more);                                                \
        path = lead(path, room, sizeof room);                        \
        return path ? REAL(name)(path, flags, mode) : -1;            \
    }                                                                \
    INSTEAD(name)
#define FOPENS(name)                                                 \
    FILE *AS(name)(const char *path, const char *mode) {             \
        char room[700];                                              \
        path = lead(path, room, sizeof room);                        \
        return path ? REAL(name)(path, mode) : NULL;                 \
    }                                                                \
    INSTEAD(name)

OPENS(open)
FOPENS(fopen)
#ifdef __linux__
OPENS(open64)
FOPENS(fopen64)

/* The devices are character devices, and the files here are not. It matters: a wait takes an ordinary file to have something to
 * read at every moment, and on the display that means that the screen is gone. */
int fstat(int fd, struct stat *to) {
    int got = REAL(fstat)(fd, to);
    if (!got && kind(fd) >= 0) to->st_mode = (to->st_mode & ~(mode_t)S_IFMT) | S_IFCHR;
    return got;
}

int epoll_ctl(int set, int what, int fd, struct epoll_event *how) {
    return kind(fd) >= 0 ? 0 : REAL(epoll_ctl)(set, what, fd, how);
}

void *mmap64(void *near, size_t n, int may, int how, int fd, off64_t at) {
    if (says[MAP] && kind(fd) == DISPLAY) {
        errno = says[MAP];
        return MAP_FAILED;
    }
    return REAL(mmap64)(near, n, may, how, fd, at);
}
#endif

void *AS(mmap)(void *near, size_t n, int may, int how, int fd, off_t at) {
    if (says[MAP] && kind(fd) == DISPLAY) {
        errno = says[MAP];
        return MAP_FAILED;
    }
    return REAL(mmap)(near, n, may, how, fd, at);
}
INSTEAD(mmap)

ssize_t AS(read)(int fd, void *to, size_t n) {
    if (kind(fd) >= 0) {
        errno = EAGAIN;
        return -1;
    }
    return REAL(read)(fd, to, n);
}
INSTEAD(read)

ssize_t AS(write)(int fd, const void *what, size_t n) {
    int number = no_hold(fd, what, n);
    if (number) {
        errno = number;
        return -1;
    }
    return REAL(write)(fd, what, n);
}
INSTEAD(write)
