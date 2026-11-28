#pragma once

#include "IMediaResolver.h"

#include <memory>
#include <string>

// Asks one resolver and hands what it cannot answer to another.
// =======================================================
// Rules:
// - No answer means no direct url, or no playlist entry: resolveMedia()
//   and listPlaylist() then return what the second resolver says,
//   timedOut included.
// - A cancelled resolve is no failure: resolveMedia() asks the second
//   resolver only while the caller still wants the result.
// =======================================================
class FallbackResolver : public IMediaResolver
{
public:
    FallbackResolver(std::shared_ptr<IMediaResolver> first_, std::shared_ptr<IMediaResolver> second_);

    ResolvedMedia resolveMedia(const std::string &target, const CancelCheck &cancelled) override;
    PlaylistListing listPlaylist(const std::string &playlistUrl, size_t maxEntries) override;

private:
    std::shared_ptr<IMediaResolver> first;
    std::shared_ptr<IMediaResolver> second;
};
