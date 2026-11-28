#include "YtresResolver.h"
#include "Check.h"

#include <ytres/http.h>

#include <QDebug>
#include <QString>

#include <algorithm>
#include <deque>
#include <fstream>
#include <map>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

static std::string readFixture(const std::string &name)
{
    std::ifstream file(std::string(YTRES_FIXTURES) + "/" + name, std::ios::binary);
    std::ostringstream body;
    body << file.rdbuf();
    return body.str();
}

static const std::string WATCH_PAGE =
    R"(<script>ytcfg.set({"INNERTUBE_CONTEXT":{"client":{"visitorData":"CgtGSVhUVVJFAAAA%3D%3D"}}});</script>)";
static const std::string LAST_SEARCH_PAGE =
    R"({"onResponseReceivedCommands":[{"appendContinuationItemsAction":{"continuationItems":[]}}]})";

// Answers each API from its own list of recorded bodies, in order, the last
// one again once the list is spent, and keeps what it was sent.
class RecordedHttp : public ytres::HttpClient
{
public:
    ytres::Result<ytres::HttpResponse> send(const ytres::HttpRequest &request) override
    {
        requests.push_back(request);
        const std::string api = apiOf(request.url);
        if (api.empty()) {
            return {{}, {200, WATCH_PAGE}};
        }
        if (api == timesOut) {
            return {{ytres::Error::Timeout, "Timeout was reached"}, {}};
        }
        std::deque<std::string> &bodies = answers[api];
        if (bodies.empty()) {
            return {{}, {200, {}}};
        }
        const std::string body = bodies.front();
        if (bodies.size() > 1) {
            bodies.pop_front();
        }
        return {{}, {200, body}};
    }

    size_t sentTo(const std::string &api) const
    {
        return static_cast<size_t>(std::count_if(requests.begin(), requests.end(), [&api](const ytres::HttpRequest &request) {
            return apiOf(request.url) == api;
        }));
    }

    std::map<std::string, std::deque<std::string>> answers;
    std::string timesOut;
    std::vector<ytres::HttpRequest> requests;

private:
    // "player", "search" or "browse"; empty for anything else.
    static std::string apiOf(const std::string &url)
    {
        for (const char *api : {"player", "search", "browse"}) {
            if (url.find(std::string("/youtubei/v1/") + api) != std::string::npos) {
                return api;
            }
        }
        return {};
    }
};

static const std::string SONG = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
static const std::string PLAYLIST = "https://www.youtube.com/playlist?list=PLC2bGavj05vj1BDIQbhCDiXywCU4_P9Pk";

static std::vector<std::string> logged;

static void keepLog(QtMsgType, const QMessageLogContext &, const QString &message)
{
    logged.push_back(message.toStdString());
}

static bool wasLogged(const std::string &part)
{
    return std::any_of(logged.begin(), logged.end(),
                       [&part](const std::string &line) { return line.find(part) != std::string::npos; });
}

int main()
{
    qInstallMessageHandler(keepLog);

    { // a link
        auto http = std::make_shared<RecordedHttp>();
        http->answers["player"] = {readFixture("player_dQw4w9WgXcQ.json")};
        const ResolvedMedia media = YtresResolver(http).resolveMedia(SONG, {});
        check(media.title == "Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)", "a link: its title");
        check(media.webpageUrl == SONG, "a link: its page");
        check(media.directUrl.find("itag=251") != std::string::npos, "a link: the Opus stream");
    }

    { // a cancelled resolve
        auto http = std::make_shared<RecordedHttp>();
        http->answers["player"] = {readFixture("player_dQw4w9WgXcQ.json")};
        logged.clear();
        const ResolvedMedia media = YtresResolver(http).resolveMedia(SONG, [] { return true; });
        check(media.directUrl.empty(), "cancelled: nothing");
        check(http->requests.empty(), "cancelled: no request");
        check(!wasLogged("ytres could not"), "cancelled: no failure logged");
    }

    { // a video that does not exist
        auto http = std::make_shared<RecordedHttp>();
        http->answers["player"] = {readFixture("player_unavailable.json")};
        logged.clear();
        const ResolvedMedia media = YtresResolver(http).resolveMedia("https://www.youtube.com/watch?v=00000000000", {});
        check(media.directUrl.empty(), "no such video: nothing");
        check(wasLogged("ytres could not resolve https://www.youtube.com/watch?v=00000000000: Unavailable: "),
              "no such video: the failure is logged with its code");
    }

    { // a search
        auto http = std::make_shared<RecordedHttp>();
        http->answers["search"] = {readFixture("search_videos.json"), readFixture("search_continuation.json")};
        YtresResolver(http).resolveMedia("ytsearch1:Dawid Podsiad\xC5\x82o", {});
        const auto player = std::find_if(http->requests.begin(), http->requests.end(), [](const ytres::HttpRequest &request) {
            return request.url.find("/youtubei/v1/player") != std::string::npos;
        });
        check(player != http->requests.end() && player->body.find("MxWXAIWsppY") != std::string::npos,
              "a search: the first video past the channel is resolved");
    }

    { // a search of live streams only
        auto http = std::make_shared<RecordedHttp>();
        http->answers["search"] = {readFixture("search_live.json"), LAST_SEARCH_PAGE};
        logged.clear();
        const ResolvedMedia media = YtresResolver(http).resolveMedia("ytsearch1:lofi hip hop radio", {});
        check(media.directUrl.empty(), "live streams only: nothing");
        check(http->sentTo("player") == 0, "live streams only: no player request");
        check(wasLogged("ytres search found no video to play"), "live streams only: said so");
    }

    { // a search that found nothing
        auto http = std::make_shared<RecordedHttp>();
        http->answers["search"] = {readFixture("search_empty.json")};
        const ResolvedMedia media = YtresResolver(http).resolveMedia("ytsearch1:qqqqqqqqqqqqqqqq", {});
        check(media.directUrl.empty(), "nothing found: nothing");
        check(http->sentTo("player") == 0, "nothing found: no player request");
    }

    { // a playlist
        auto http = std::make_shared<RecordedHttp>();
        http->answers["browse"] = {readFixture("playlist_small.json")};
        const PlaylistListing listing = YtresResolver(http).listPlaylist(PLAYLIST, 100);
        check(listing.title == "Our favourite Lex Fridman Podcast Episodes", "a playlist: its title");
        check(listing.totalCount == 7, "a playlist: its count");
        check(listing.entries.size() == 7 && listing.entries[0].webpageUrl == "https://www.youtube.com/watch?v=DxREm3s1scA"
                  && listing.entries[0].title.rfind("Elon Musk: SpaceX", 0) == 0
                  && listing.entries[6].webpageUrl == "https://www.youtube.com/watch?v=KOwm7GUjcg8",
              "a playlist: its entries, as watch urls with titles");
        check(!listing.timedOut, "a playlist: no timeout");
    }

    { // a playlist that does not exist
        auto http = std::make_shared<RecordedHttp>();
        http->answers["browse"] = {readFixture("playlist_missing.json")};
        const PlaylistListing listing =
            YtresResolver(http).listPlaylist("https://www.youtube.com/playlist?list=PL" + std::string(32, 'x'), 100);
        check(listing.entries.empty(), "no such playlist: no entries");
        check(!listing.timedOut, "no such playlist: no timeout");
    }

    { // a mix
        auto http = std::make_shared<RecordedHttp>();
        logged.clear();
        const PlaylistListing listing = YtresResolver(http).listPlaylist(SONG + "&list=RDdQw4w9WgXcQ&start_radio=1", 100);
        check(listing.entries.empty() && !listing.timedOut, "a mix: no entries");
        check(http->requests.empty(), "a mix: no request");
        check(wasLogged(": BadInput: "), "a mix: BadInput is logged");
    }

    { // a playlist that times out
        auto http = std::make_shared<RecordedHttp>();
        http->timesOut = "browse";
        const PlaylistListing listing = YtresResolver(http).listPlaylist(PLAYLIST, 100);
        check(listing.entries.empty(), "timed out: no entries");
        check(listing.timedOut, "timed out: said so");
    }

    return summary();
}
