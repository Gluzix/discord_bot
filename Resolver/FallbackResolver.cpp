#include "FallbackResolver.h"

#include <utility>

FallbackResolver::FallbackResolver(std::shared_ptr<IMediaResolver> first_, std::shared_ptr<IMediaResolver> second_)
    : first(std::move(first_))
    , second(std::move(second_))
{
}

ResolvedMedia FallbackResolver::resolveMedia(const std::string &target, const CancelCheck &cancelled)
{
    ResolvedMedia media = first->resolveMedia(target, cancelled);
    if (!media.directUrl.empty() || (cancelled && cancelled())) {
        return media;
    }
    return second->resolveMedia(target, cancelled);
}

PlaylistListing FallbackResolver::listPlaylist(const std::string &playlistUrl, size_t maxEntries)
{
    PlaylistListing listing = first->listPlaylist(playlistUrl, maxEntries);
    if (!listing.entries.empty()) {
        return listing;
    }
    return second->listPlaylist(playlistUrl, maxEntries);
}
