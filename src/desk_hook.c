/*
 * desk_hook.c — Ultra-fast (~1.2 ms) zero-dependency CLI hook bridge for Desk Agents.
 *
 * Supports Claude Code, Codex CLI, Antigravity (strict protojson stdout contract),
 * OpenCode, Hermes, and generic shell hooks. Never fails (always exits 0) so it can
 * never interrupt any AI coding CLI even when the overlay daemon is stopped.
 */

#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

static void str_tolower(char *dst, size_t cap, const char *src) {
    size_t i = 0;
    while (src && src[i] && i + 1 < cap) {
        dst[i] = (char)tolower((unsigned char)src[i]);
        i++;
    }
    dst[i] = '\0';
}

static int str_icontains(const char *hay, const char *needle) {
    if (!hay || !needle || !*needle) return 0;
    size_t nlen = strlen(needle);
    for (const char *p = hay; *p; p++) {
        size_t i = 0;
        while (i < nlen && p[i] && tolower((unsigned char)p[i]) == tolower((unsigned char)needle[i])) {
            i++;
        }
        if (i == nlen) return 1;
    }
    return 0;
}

static const char *find_json_key(const char *json, const char *key) {
    char pat[128];
    int plen = snprintf(pat, sizeof(pat), "\"%s\"", key);
    if (plen <= 0 || (size_t)plen >= sizeof(pat)) return NULL;
    const char *p = json;
    while ((p = strstr(p, pat)) != NULL) {
        const char *q = p + plen;
        while (*q && isspace((unsigned char)*q)) q++;
        if (*q == ':') {
            q++;
            while (*q && isspace((unsigned char)*q)) q++;
            return q;
        }
        p += plen;
    }
    return NULL;
}

static int json_extract_string(const char *json, const char *key, char *out, size_t cap) {
    out[0] = '\0';
    if (!json || !*json) return 0;
    const char *q = find_json_key(json, key);
    if (!q || *q != '"') return 0;
    q++;
    size_t n = 0;
    while (*q && *q != '"' && n + 1 < cap) {
        if (*q == '\\' && q[1]) {
            q++;
            if (*q == 'n' || *q == 'r') out[n++] = ' ';
            else if (*q == 't') out[n++] = ' ';
            else out[n++] = *q;
        } else {
            out[n++] = *q;
        }
        q++;
    }
    out[n] = '\0';
    return n > 0;
}

static int json_extract_int(const char *json, const char *key, int *out_val) {
    if (!json || !*json) return 0;
    const char *q = find_json_key(json, key);
    if (!q || (!isdigit((unsigned char)*q) && *q != '-')) return 0;
    char *endp = NULL;
    long v = strtol(q, &endp, 10);
    if (endp == q) return 0;
    *out_val = (int)v;
    return 1;
}

static void json_escape(char *dst, size_t cap, const char *src) {
    size_t n = 0;
    for (const char *p = src; p && *p && n + 2 < cap; p++) {
        unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\') {
            if (n + 2 >= cap) break;
            dst[n++] = '\\';
            dst[n++] = (char)c;
        } else if (c < 0x20) {
            dst[n++] = ' ';
        } else {
            dst[n++] = (char)c;
        }
    }
    dst[n] = '\0';
}

static const char *base_name(const char *path) {
    const char *slash = strrchr(path, '/');
    return (slash && slash[1]) ? slash + 1 : path;
}

static size_t read_stdin_nonblock(char *buf, size_t cap) {
    if (isatty(STDIN_FILENO)) {
        buf[0] = '\0';
        return 0;
    }
    fd_set rfds;
    FD_ZERO(&rfds);
    FD_SET(STDIN_FILENO, &rfds);
    struct timeval tv = {0, 35000}; /* 35 ms max wait */
    int rc = select(STDIN_FILENO + 1, &rfds, NULL, NULL, &tv);
    if (rc <= 0) {
        buf[0] = '\0';
        return 0;
    }
    size_t total = 0;
    while (total + 1 < cap) {
        ssize_t n = read(STDIN_FILENO, buf + total, cap - 1 - total);
        if (n <= 0) break;
        total += (size_t)n;
        /* Check if more bytes are immediately ready */
        FD_ZERO(&rfds);
        FD_SET(STDIN_FILENO, &rfds);
        struct timeval tv2 = {0, 2000};
        if (select(STDIN_FILENO + 1, &rfds, NULL, NULL, &tv2) <= 0) break;
    }
    buf[total] = '\0';
    return total;
}

static void emit_antigravity_stdout(const char *raw_event) {
    if (strcmp(raw_event, "stop") == 0) {
        fputs("{\"decision\":\"stop\"}\n", stdout);
    } else {
        fputs("{}\n", stdout);
    }
    fflush(stdout);
}

static void send_ipc_hook(const char *src, const char *ev, const char *detail, const char *cwd) {
    char sock_path[256];
    const char *override = getenv("DESK_AGENTS_SOCK");
    if (override && *override) {
        snprintf(sock_path, sizeof(sock_path), "%s", override);
    } else {
        const char *rt = getenv("XDG_RUNTIME_DIR");
        if (rt && *rt) {
            snprintf(sock_path, sizeof(sock_path), "%s/desk-agents.sock", rt);
        } else {
            snprintf(sock_path, sizeof(sock_path), "/run/user/%u/desk-agents.sock", (unsigned)getuid());
        }
    }

    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return;

    struct timeval tv = {0, 120000}; /* 120 ms */
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    if (strlen(sock_path) >= sizeof(addr.sun_path)) {
        close(fd);
        return;
    }
    strcpy(addr.sun_path, sock_path);

    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0) {
        char e_src[64], e_ev[64], e_det[192], e_cwd[256], payload[768];
        json_escape(e_src, sizeof(e_src), src);
        json_escape(e_ev, sizeof(e_ev), ev);
        json_escape(e_det, sizeof(e_det), detail);
        json_escape(e_cwd, sizeof(e_cwd), cwd);
        int len = snprintf(
            payload, sizeof(payload),
            "{\"cmd\":\"hook\",\"source\":\"%s\",\"event\":\"%s\",\"detail\":\"%s\",\"cwd\":\"%s\"}\n",
            e_src, e_ev, e_det, e_cwd
        );
        if (len > 0 && (size_t)len < sizeof(payload)) {
            (void)send(fd, payload, (size_t)len, MSG_NOSIGNAL);
            char resp[256];
            (void)recv(fd, resp, sizeof(resp), 0);
        }
    }
    close(fd);
}

int main(int argc, char **argv) {
    if (argc < 2) return 0;

    char src[48] = "cli";
    char raw_ev[48] = "";
    char ev[48] = "";
    char detail[96] = "";

    if (argc == 2) {
        str_tolower(raw_ev, sizeof(raw_ev), argv[1]);
    } else {
        str_tolower(src, sizeof(src), argv[1]);
        str_tolower(raw_ev, sizeof(raw_ev), argv[2]);
        size_t pos = 0;
        for (int i = 3; i < argc && pos + 2 < sizeof(detail); i++) {
            if (i > 3) detail[pos++] = ' ';
            int w = snprintf(detail + pos, sizeof(detail) - pos, "%s", argv[i]);
            if (w > 0) pos += (size_t)w;
        }
    }
    snprintf(ev, sizeof(ev), "%s", raw_ev);

    int is_agy = (strcmp(src, "antigravity") == 0 || strcmp(src, "agy") == 0);
    if (is_agy) {
        snprintf(src, sizeof(src), "antigravity");
    }

    static char stdin_buf[65536];
    size_t slen = read_stdin_nonblock(stdin_buf, sizeof(stdin_buf));
    int should_send = 1;

    if (is_agy) {
        /* Antigravity camelCase stdin payloads */
        if (strcmp(ev, "pre-invocation") == 0) {
            int inv_num = 0;
            if (slen > 0 && json_extract_int(stdin_buf, "invocationNum", &inv_num) && inv_num > 0) {
                should_send = 0; /* Only trigger once per turn at invocationNum == 0 */
            } else {
                snprintf(ev, sizeof(ev), "prompt");
            }
        } else if (strcmp(ev, "pre-tool") == 0) {
            if (!detail[0] && slen > 0) {
                const char *tc = find_json_key(stdin_buf, "toolCall");
                char tname[48] = "", extra[48] = "";
                if (tc && json_extract_string(tc, "name", tname, sizeof(tname))) {
                    if (json_extract_string(tc, "CommandLine", extra, sizeof(extra))) {
                        snprintf(detail, sizeof(detail), "%s: %.26s", tname, extra);
                    } else if (json_extract_string(tc, "Path", extra, sizeof(extra))) {
                        snprintf(detail, sizeof(detail), "%s: %.26s", tname, base_name(extra));
                    } else {
                        snprintf(detail, sizeof(detail), "%s", tname);
                    }
                }
            }
        } else if (strcmp(ev, "post-tool") == 0) {
            char err_str[64] = "";
            if (slen > 0 && json_extract_string(stdin_buf, "error", err_str, sizeof(err_str))) {
                snprintf(ev, sizeof(ev), "error");
                if (!detail[0]) {
                    const char *tc = find_json_key(stdin_buf, "toolCall");
                    char tname[40] = "";
                    if (tc && json_extract_string(tc, "name", tname, sizeof(tname))) {
                        snprintf(detail, sizeof(detail), "%s: %.30s", tname, err_str);
                    } else {
                        snprintf(detail, sizeof(detail), "%.56s", err_str);
                    }
                }
            } else {
                should_send = 0; /* Normal tool completion: keep working/thinking without toast spam */
            }
        } else if (strcmp(ev, "stop") == 0) {
            char reason[48] = "", err_str[64] = "";
            json_extract_string(stdin_buf, "terminationReason", reason, sizeof(reason));
            json_extract_string(stdin_buf, "error", err_str, sizeof(err_str));
            if (strcmp(reason, "ERROR") == 0 || err_str[0]) {
                snprintf(ev, sizeof(ev), "error");
                if (!detail[0] && err_str[0]) snprintf(detail, sizeof(detail), "%.56s", err_str);
            } else {
                snprintf(ev, sizeof(ev), "done");
            }
        } else if (strcmp(ev, "session-start") == 0) {
            snprintf(ev, sizeof(ev), "idle");
        }
    } else {
        /* Claude Code, Codex CLI, OpenCode, Hermes, Shell */
        if (strcmp(ev, "stop") == 0 || strcmp(ev, "subagent-stop") == 0) {
            snprintf(ev, sizeof(ev), "done");
        } else if (strcmp(ev, "post-tool-fail") == 0) {
            snprintf(ev, sizeof(ev), "error");
        } else if (strcmp(ev, "permission-request") == 0 || strcmp(ev, "permission") == 0) {
            snprintf(ev, sizeof(ev), "approval");
        }

        if (slen > 0) {
            char tname[48] = "", cmd[48] = "", fpath[96] = "", ntype[48] = "", msg[80] = "", err_str[64] = "";
            json_extract_string(stdin_buf, "tool_name", tname, sizeof(tname));
            json_extract_string(stdin_buf, "notification_type", ntype, sizeof(ntype));
            json_extract_string(stdin_buf, "message", msg, sizeof(msg));
            json_extract_string(stdin_buf, "error", err_str, sizeof(err_str));

            if (strcmp(ev, "post-tool") == 0) {
                if (err_str[0]) {
                    snprintf(ev, sizeof(ev), "error");
                    if (!detail[0]) snprintf(detail, sizeof(detail), "%s", tname[0] ? tname : err_str);
                } else {
                    should_send = 0;
                }
            } else if (strcmp(ev, "pre-tool") == 0 || strcmp(ev, "tool") == 0 ||
                       strcmp(ev, "working") == 0 || strcmp(ev, "error") == 0 ||
                       strcmp(ev, "approval") == 0) {
                if (!detail[0] && tname[0]) {
                    if (json_extract_string(stdin_buf, "command", cmd, sizeof(cmd))) {
                        snprintf(detail, sizeof(detail), "%s: %.26s", tname, cmd);
                    } else if (json_extract_string(stdin_buf, "file_path", fpath, sizeof(fpath))) {
                        snprintf(detail, sizeof(detail), "%s: %.26s", tname, base_name(fpath));
                    } else {
                        snprintf(detail, sizeof(detail), "%s", tname);
                    }
                }
            } else if (strcmp(ev, "notification") == 0) {
                if (str_icontains(ntype, "permission") || str_icontains(msg, "permission") || str_icontains(msg, "approve")) {
                    snprintf(ev, sizeof(ev), "approval");
                    if (!detail[0]) snprintf(detail, sizeof(detail), "%s", msg[0] ? msg : "Approval required");
                } else if (str_icontains(ntype, "idle")) {
                    snprintf(ev, sizeof(ev), "done");
                    if (!detail[0]) snprintf(detail, sizeof(detail), "Waiting for input");
                } else {
                    snprintf(ev, sizeof(ev), "%s", msg[0] ? "approval" : "start");
                    if (!detail[0] && msg[0]) snprintf(detail, sizeof(detail), "%.44s", msg);
                }
            }
        }
    }

    if (strlen(detail) > 60) detail[60] = '\0';

    char cwd_buf[192] = "";
    if (slen > 0) {
        json_extract_string(stdin_buf, "cwd", cwd_buf, sizeof(cwd_buf));
    }
    if (!cwd_buf[0]) {
        if (!getcwd(cwd_buf, sizeof(cwd_buf))) cwd_buf[0] = '\0';
    }

    if (should_send) {
        send_ipc_hook(src, ev, detail, cwd_buf);
    }

    if (is_agy) {
        emit_antigravity_stdout(raw_ev);
    }
    return 0;
}
