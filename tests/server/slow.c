/* A disk that does not answer. It is loaded ahead of the C library of a program that knows nothing of it. Of the programs
 * that this one starts, only those of the same file have it too: others may be made so that they cannot start with it.
 *
 *   SLOW        the file whose opening waits; every other one is opened as it is
 *   SLOW_WHEN   it waits as long as there is a file of this name
 *   SLOW_LOG    here each opening leaves a line, before it waits: the number of its process
 *
 *   SLOW_IN     the file of the program
 *
 * It waits with the file already open: what is put in its place meanwhile is not what this one will read. */
#ifdef __linux__
#define _GNU_SOURCE
#include <dlfcn.h>
#endif
#include <fcntl.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifdef __linux__
#define LOADS "LD_PRELOAD"
#define REAL(name) ((__typeof__(&name))dlsym(RTLD_NEXT, #name))
#define AS(name) name
#define INSTEAD(name)
#else
#define LOADS "DYLD_INSERT_LIBRARIES"
#define REAL(name) name
#define AS(name) my_##name
#define INSTEAD(name) \
    __attribute__((used, section("__DATA,__interpose"))) static const void *const pair_##name[2] = {(void *)my_##name, (void *)name};
#endif

enum { OWN = 5, MOST = 512 };
static const char *const names[OWN] = {LOADS, "SLOW", "SLOW_WHEN", "SLOW_LOG", "SLOW_IN"};
static char own[OWN][1200];
static int is_set;

/* Now, for the program may forget its environment. */
__attribute__((constructor)) static void begin(void) {
    for (int i = 0; i < OWN; i++) {
        const char *value = getenv(names[i]);
        if (!value) return;
        snprintf(own[i], sizeof own[i], "%s=%s", names[i], value);
    }
    is_set = 1;
}

static const char *value(int i) { return own[i] + strlen(names[i]) + 1; }

static int is_slow(const char *path) { return is_set && path && !strcmp(path, value(1)); }

static void hold(void) {
    char line[32];
    int n = snprintf(line, sizeof line, "%d\n", (int)getpid());
    int log = REAL(open)(value(3), O_WRONLY | O_CREAT | O_APPEND, 0600);
    if (log >= 0) {
        if (write(log, line, n) != n) abort();
        close(log);
    }
    while (!access(value(2), F_OK)) usleep(5000);
}

#define OPENS(name)                                     \
    int AS(name)(const char *path, int how, ...) {      \
        mode_t mode = 0;                                \
        if (how & O_CREAT) {                            \
            va_list more;                               \
            va_start(more, how);                        \
            mode = va_arg(more, int);                   \
            va_end(more);                               \
        }                                               \
        int fd = REAL(name)(path, how, mode);           \
        if (fd >= 0 && is_slow(path)) hold();           \
        return fd;                                      \
    }                                                   \
    INSTEAD(name)

OPENS(open)
#ifdef __linux__
OPENS(open64)
#endif

/* The same environment, and what this library needs if it is to be in this program. */
static char *const *with(const char *path, char *const *env, char **room) {
    int n = 0;
    if (!is_set || !path || strcmp(path, value(4))) return env;
    for (; env && *env; env++) {
        int is_own = 0;
        for (int i = 0; i < OWN; i++) is_own |= !strncmp(*env, own[i], strlen(names[i]) + 1);
        if (is_own) continue;
        if (n == MOST) abort();
        room[n++] = *env;
    }
    for (int i = 0; i < OWN; i++) room[n++] = own[i];
    room[n] = NULL;
    return room;
}

extern char **environ;

int AS(execve)(const char *path, char *const argv[], char *const env[]) {
    char *room[MOST + OWN + 1];
    return REAL(execve)(path, argv, with(path, env, room));
}
INSTEAD(execve)

int AS(execvp)(const char *path, char *const argv[]) {
    char *room[MOST + OWN + 1];
    environ = (char **)with(path, environ, room);
    return REAL(execvp)(path, argv);
}
INSTEAD(execvp)

#define SPAWNS(name)                                                                                                         \
    int AS(name)(pid_t * pid, const char *path, const posix_spawn_file_actions_t *files, const posix_spawnattr_t *how,       \
                 char *const argv[], char *const env[]) {                                                                    \
        char *room[MOST + OWN + 1];                                                                                          \
        return REAL(name)(pid, path, files, how, argv, with(path, env, room));                                                     \
    }                                                                                                                        \
    INSTEAD(name)

SPAWNS(posix_spawn)
SPAWNS(posix_spawnp)
