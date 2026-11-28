#pragma once

#include "IMediaResolver.h"

#include <ytres/ytres.h>

#include <memory>
#include <string>

// Resolves with the ytres library: YouTube is asked from this process.
// =======================================================
// Rules:
// - Anything the library reports but Ok is no answer here (no direct url,
//   no entries), in resolveMedia() and listPlaylist(): FallbackResolver
//   hands such a question to yt-dlp.
// - The library resolves neither a live stream nor a scheduled one, so a
//   search plays its first result that is neither (firstVideoId()).
// - resolveMedia() and listPlaylist() take no lock, though the resolver
//   thread, the decoder and /playlist call them at once: the library lets
//   one ytres::Resolver be called from several threads (ytres.h).
// =======================================================
class YtresResolver : public IMediaResolver
{
public:
    // http carries the library's requests; null means its own libcurl.
    explicit YtresResolver(std::shared_ptr<ytres::HttpClient> http = nullptr);

    ResolvedMedia resolveMedia(const std::string &target, const CancelCheck &cancelled) override;
    PlaylistListing listPlaylist(const std::string &playlistUrl, size_t maxEntries) override;

private:
    // The id of the first search result that can be played; empty when
    // there is none.
    std::string firstVideoId(const std::string &query, const CancelCheck &cancelled);

    ytres::Resolver resolver;

    static constexpr size_t SEARCH_RESULTS = 5;
    static const std::string SEARCH_PREFIX; // "ytsearch1:", as YtDlpResolver's
};
