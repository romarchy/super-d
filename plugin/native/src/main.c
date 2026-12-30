#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <unistd.h>

#include "sd.h"

int main(int argc, char **argv)
{
    pid_t parent = getppid();
    prctl(PR_SET_PDEATHSIG, SIGTERM);
    if (getppid() != parent)
        return 1;
    if (argc >= 2 && !strcmp(argv[1], "send"))
        return run_sender(argc - 1, argv + 1);
    if (argc >= 2 && !strcmp(argv[1], "view"))
        return run_viewer(argc - 1, argv + 1);
    fprintf(stderr, "usage: sd-stream send|view [options]\n");
    return 2;
}
