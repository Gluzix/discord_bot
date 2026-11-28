#include "FallbackResolver.h"
#include "Check.h"

#include <memory>
#include <string>
#include <vector>

// Records what it is asked and gives the answer it was given.
class ScriptedResolver : public IMediaResolver
{
public:
    ResolvedMedia resolveMedia(const std::string &target, const CancelCheck &cancelled) override
    {
        targets.push_back(target);
        checks.push_back(cancelled);
        return media;
    }

    PlaylistListing listPlaylist(const std::string &playlistUrl, size_t maxEntries) override
    {
        targets.push_back(playlistUrl);
        sizes.push_back(maxEntries);
        return listing;
    }

    ResolvedMedia media;
    PlaylistListing listing;
    std::vector<std::string> targets;
    std::vector<CancelCheck> checks;
    std::vector<size_t> sizes;
};

static const std::string SONG = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
static const std::string PLAYLIST = "https://www.youtube.com/playlist?list=PLx";

static ResolvedMedia found(const std::string &title)
{
    return {title, SONG, "https://rr1---sn-x.googlevideo.com/videoplayback?" + title};
}

static PlaylistListing listed(const std::string &title)
{
    PlaylistListing listing;
    listing.title = title;
    listing.totalCount = 1;
    listing.entries = {{SONG, title}};
    return listing;
}

int main()
{
    { // an answer from the first
        auto first = std::make_shared<ScriptedResolver>();
        auto second = std::make_shared<ScriptedResolver>();
        first->media = found("first");
        second->media = found("second");
        const ResolvedMedia media = FallbackResolver(first, second).resolveMedia(SONG, {});
        check(media.title == "first" && media.directUrl == found("first").directUrl, "an answer: the first's");
        check(first->targets.size() == 1 && second->targets.empty(), "an answer: the second is not asked");
    }

    { // no answer from the first
        auto first = std::make_shared<ScriptedResolver>();
        auto second = std::make_shared<ScriptedResolver>();
        second->media = found("second");
        bool cancelled = false;
        const ResolvedMedia media = FallbackResolver(first, second).resolveMedia(SONG, [&cancelled] { return cancelled; });
        check(media.title == "second" && media.directUrl == found("second").directUrl, "no answer: the second's");
        check(second->targets.size() == 1 && second->targets[0] == SONG, "no answer: the second asked for the same target");
        cancelled = true;
        check(second->checks.size() == 1 && second->checks[0] && second->checks[0](),
              "no answer: the second gets the caller's check");
    }

    { // no answer, and cancelled
        auto first = std::make_shared<ScriptedResolver>();
        auto second = std::make_shared<ScriptedResolver>();
        second->media = found("second");
        const ResolvedMedia media = FallbackResolver(first, second).resolveMedia(SONG, [] { return true; });
        check(media.directUrl.empty(), "cancelled: nothing");
        check(first->targets.size() == 1 && second->targets.empty(), "cancelled: the second is not asked");
    }

    { // a listing from the first
        auto first = std::make_shared<ScriptedResolver>();
        auto second = std::make_shared<ScriptedResolver>();
        first->listing = listed("first");
        second->listing = listed("second");
        const PlaylistListing listing = FallbackResolver(first, second).listPlaylist(PLAYLIST, 100);
        check(listing.title == "first" && listing.entries.size() == 1, "a listing: the first's");
        check(first->sizes.size() == 1 && first->sizes[0] == 100 && second->targets.empty(),
              "a listing: the second is not asked");
    }

    { // an empty listing from the first
        auto first = std::make_shared<ScriptedResolver>();
        auto second = std::make_shared<ScriptedResolver>();
        first->listing.title = "first";
        second->listing = listed("second");
        const PlaylistListing listing = FallbackResolver(first, second).listPlaylist(PLAYLIST, 100);
        check(listing.title == "second" && listing.entries.size() == 1 && listing.totalCount == 1,
              "an empty listing: the second's, whole");
        check(second->targets.size() == 1 && second->targets[0] == PLAYLIST && second->sizes[0] == 100,
              "an empty listing: the second asked for the same playlist and size");
    }

    { // an empty listing that timed out
        auto first = std::make_shared<ScriptedResolver>();
        auto second = std::make_shared<ScriptedResolver>();
        first->listing.timedOut = true;
        second->listing.timedOut = true;
        const PlaylistListing timedOut = FallbackResolver(first, second).listPlaylist(PLAYLIST, 100);
        check(second->targets.size() == 1, "timed out: the second is still asked");
        check(timedOut.timedOut, "timed out: the second's timeout is kept");

        second->listing = listed("second");
        check(!FallbackResolver(first, second).listPlaylist(PLAYLIST, 100).timedOut,
              "timed out: the second's answer replaces the first's timeout");
    }

    return summary();
}
