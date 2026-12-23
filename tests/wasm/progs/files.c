/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* A WASI program for wasm's test: a directory listed (fd_readdir), a file's
 * size (stat), a directory made, a file renamed and removed, and a device
 * file read (/dev/random through random_get, /proc through fopen). */
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void)
{
    DIR *d = opendir("/sd");
    if (!d) { perror("opendir"); return 1; }
    int n = 0, readme = 0;
    struct dirent *e;
    while ((e = readdir(d))) {
        n++;
        if (strcmp(e->d_name, "README.TXT") == 0) readme = 1;
    }
    closedir(d);
    printf("listed %s\n", n >= 3 && readme ? "ok" : "wrong");

    struct stat st;
    printf("stat %s\n", stat("/sd/PATTERN.BIN", &st) == 0 && st.st_size == 40000 && S_ISREG(st.st_mode) ? "ok" : "wrong");
    printf("stat dir %s\n", stat("/sd/DOCS", &st) == 0 && S_ISDIR(st.st_mode) ? "ok" : "wrong");
    printf("stat missing %s\n", stat("/sd/nothing-here", &st) != 0 ? "ok" : "wrong");

    int ok = mkdir("/tmp/wdir", 0755) == 0;
    FILE *f = fopen("/tmp/wdir/a", "w");
    ok = ok && f && fputs("x", f) >= 0 && fclose(f) == 0;
    ok = ok && rename("/tmp/wdir/a", "/tmp/wdir/b") == 0;
    ok = ok && access("/tmp/wdir/b", F_OK) == 0 && access("/tmp/wdir/a", F_OK) != 0;
    ok = ok && unlink("/tmp/wdir/b") == 0 && rmdir("/tmp/wdir") == 0;
    printf("paths %s\n", ok ? "ok" : "wrong");

    unsigned char r[16] = { 0 };
    arc4random_buf(r, sizeof r);
    int nz = 0;
    for (int i = 0; i < 16; i++) nz += r[i] != 0;
    printf("random %s\n", nz > 8 ? "ok" : "wrong");

    char line[64] = { 0 };
    f = fopen("/proc/self/ns", "r");
    printf("proc %s\n", f && fgets(line, sizeof line, f) && strncmp(line, "bind", 4) == 0 ? "ok" : "wrong");
    return 0;
}
