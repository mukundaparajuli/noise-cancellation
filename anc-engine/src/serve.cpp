// `anc_engine --serve DIR`: control socket (DIR/control.sock, line-delimited JSON request/response)
// and telemetry socket (DIR/telemetry.sock, binary FrameHdr + 3*block float32 per period).
#include <arpa/inet.h>
#include <csignal>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <thread>
#include <vector>
#include "anc/session.h"

namespace anc {

static std::map<std::string, std::string> parse_flat_json(const std::string& s) {
    std::map<std::string, std::string> m; size_t i = 0;
    auto skip = [&] { while (i < s.size() && isspace((unsigned char)s[i])) ++i; };
    auto str = [&] { std::string o; ++i; while (i < s.size() && s[i] != '"') { if (s[i] == '\\' && i + 1 < s.size()) ++i; o += s[i++]; } ++i; return o; };
    skip(); if (i >= s.size() || s[i] != '{') throw std::runtime_error("expected object"); ++i;
    while (true) {
        skip(); if (i < s.size() && s[i] == '}') break;
        if (i >= s.size() || s[i] != '"') throw std::runtime_error("expected key");
        std::string k = str(); skip(); if (s[i++] != ':') throw std::runtime_error("expected ':'"); skip();
        std::string v;
        if (s[i] == '"') v = str(); else { while (i < s.size() && s[i] != ',' && s[i] != '}') v += s[i++]; while (!v.empty() && isspace((unsigned char)v.back())) v.pop_back(); }
        m[k] = v; skip(); if (i < s.size() && s[i] == ',') ++i;
    }
    return m;
}

static int listen_unix(const std::string& path) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0); sockaddr_un a{}; a.sun_family = AF_UNIX;
    if (path.size() >= sizeof a.sun_path) throw std::runtime_error("socket path too long");
    std::strcpy(a.sun_path, path.c_str()); unlink(path.c_str());
    if (bind(fd, (sockaddr*)&a, sizeof a) < 0 || listen(fd, 4) < 0) throw std::runtime_error("cannot bind " + path);
    chmod(path.c_str(), 0600);
    return fd;
}
static bool write_all(int fd, const void* p, size_t n) {
    const char* c = (const char*)p; while (n) { ssize_t w = send(fd, c, n, MSG_NOSIGNAL); if (w <= 0) return false; c += w; n -= (size_t)w; } return true;
}

int serve(std::unique_ptr<AudioDevice> dev, SimDevice* sim, const Params& p, const std::string& dir) {
    signal(SIGPIPE, SIG_IGN);
    mkdir(dir.c_str(), 0700);
    Session sess(std::move(dev), sim, p);
    static Session* g = &sess; signal(SIGINT, [](int) { g->stop(); }); signal(SIGTERM, [](int) { g->stop(); });
    int cfd = listen_unix(dir + "/control.sock"), tfd = listen_unix(dir + "/telemetry.sock");
    std::atomic<bool> quit{false};

    std::thread ctl([&] {                       // control: one thread per client, requests handled one line at a time
        while (!quit) {
            int c = accept(cfd, nullptr, nullptr); if (c < 0) break;
            std::thread([&, c] {
                std::string buf; char tmp[4096]; ssize_t n;
                while ((n = recv(c, tmp, sizeof tmp, 0)) > 0) {
                    buf.append(tmp, n); size_t nl;
                    while ((nl = buf.find('\n')) != std::string::npos) {
                        std::string line = buf.substr(0, nl); buf.erase(0, nl + 1); std::string rep;
                        try { rep = sess.command(parse_flat_json(line)); } catch (const std::exception& e) { rep = jerr(e.what()); }
                        rep += '\n'; if (!write_all(c, rep.data(), rep.size())) break;
                    }
                }
                close(c);
            }).detach();
        }
    });
    std::thread tel([&] {                       // telemetry: one consumer at a time; frames are discarded when nobody listens
        int client = -1; FrameHdr h; std::vector<float> d;
        timeval tv{0, 200000}; setsockopt(tfd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        while (!quit) {
            if (client < 0) { client = accept(tfd, nullptr, nullptr); }   // times out every 200 ms (so we can notice quit)
            bool got = false;
            while (sess.pop_frame(h, d)) {
                got = true;
                if (client >= 0 && (!write_all(client, &h, sizeof h) || !write_all(client, d.data(), d.size() * 4))) { close(client); client = -1; }
            }
            if (!got) usleep(1000);
            if (client < 0 && !got) continue;
        }
        if (client >= 0) close(client);
    });
    std::printf("anc_engine serving: %s/control.sock, %s/telemetry.sock  [SOURCE: %s]\n", dir.c_str(), dir.c_str(), sim ? "simulation" : "hardware"); std::fflush(stdout);
    sess.run();
    quit = true; shutdown(cfd, SHUT_RDWR); close(cfd); close(tfd);
    ctl.join(); tel.join();
    unlink((dir + "/control.sock").c_str()); unlink((dir + "/telemetry.sock").c_str());
    return 0;
}
}  // namespace anc
