#include "PcmResampler.h"

#include <QString>
#include <QtGlobal>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <vector>

static const char *USAGE =
    "usage: stream_probe <url> <out.pcm> [--fresh=<url> | --fresh-empty] [--seek=<seconds>]\n";

static void printLog(QtMsgType, const QMessageLogContext &, const QString &message)
{
    std::printf("log: %s\n", message.toUtf8().constData());
    std::fflush(stdout);
}

static const char *nameOf(PcmResampler::Result result)
{
    switch (result) {
    case PcmResampler::Result::Ok: return "Ok";
    case PcmResampler::Result::OpenFailed: return "OpenFailed";
    case PcmResampler::Result::ReadFailed: return "ReadFailed";
    case PcmResampler::Result::NoAudio: return "NoAudio";
    }
    return "?";
}

static const char *nameOf(PcmResampler::RunEnd end)
{
    switch (end) {
    case PcmResampler::RunEnd::EndOfStream: return "EndOfStream";
    case PcmResampler::RunEnd::ReadError: return "ReadError";
    case PcmResampler::RunEnd::Stopped: return "Stopped";
    }
    return "?";
}

static bool startsWith(const std::string &text, const std::string &prefix)
{
    return text.compare(0, prefix.size(), prefix) == 0;
}

int main(int argc, char **argv)
{
    qInstallMessageHandler(printLog);

    if (argc < 3) {
        std::fputs(USAGE, stderr);
        return 2;
    }
    const std::string url = argv[1];
    const std::string outPath = argv[2];
    bool offersFresh = false;
    std::string freshAnswer;
    bool seeks = false;
    double seekSeconds = 0;
    for (int i = 3; i < argc; ++i) {
        const std::string argument = argv[i];
        if (startsWith(argument, "--fresh=") && !offersFresh) {
            offersFresh = true;
            freshAnswer = argument.substr(8);
        } else if (argument == "--fresh-empty" && !offersFresh) {
            offersFresh = true;
        } else if (startsWith(argument, "--seek=") && !seeks) {
            const std::string number = argument.substr(7);
            char *end = nullptr;
            seekSeconds = std::strtod(number.c_str(), &end);
            if (number.empty() || *end != '\0' || seekSeconds < 0) {
                std::fputs(USAGE, stderr);
                return 2;
            }
            seeks = true;
        } else {
            std::fputs(USAGE, stderr);
            return 2;
        }
    }

    int asked = 0;
    PcmResampler::FreshUrl fresh;
    if (offersFresh) {
        fresh = [&asked, freshAnswer] {
            ++asked;
            std::printf("fresh url asked\n");
            std::fflush(stdout);
            return freshAnswer;
        };
    }

    std::vector<uint8_t> pcm;
    PcmResampler::Result opened = PcmResampler::Result::OpenFailed;
    const char *runName = "none";
    { // its destructor logs, and the result must be the last line
        PcmResampler resampler(11520); // dpp::send_audio_raw_max_length
        opened = resampler.open(url, fresh);
        if (opened == PcmResampler::Result::Ok) {
            if (seeks) {
                resampler.requestSeek(seekSeconds, 1);
            }
            const PcmResampler::RunEnd end = resampler.run(
                [&pcm](std::vector<uint8_t> packet) { pcm.insert(pcm.end(), packet.begin(), packet.end()); },
                [] { return true; }, {});
            runName = nameOf(end);
        }
    }

    std::ofstream out(outPath, std::ios::binary);
    out.write(reinterpret_cast<const char *>(pcm.data()), static_cast<std::streamsize>(pcm.size()));
    out.close();
    if (!out) {
        std::fprintf(stderr, "cannot write %s\n", outPath.c_str());
        return 1;
    }

    std::printf("open=%s run=%s bytes=%zu asked=%d\n", nameOf(opened), runName, pcm.size(), asked);
    std::fflush(stdout);
    return 0;
}
