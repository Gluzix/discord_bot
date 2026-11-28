#include "YtresResolver.h"

#include <QDebug>
#include <QString>
#include <optional>
#include <string_view>
#include <utility>
#include <vector>

const std::string YtresResolver::SEARCH_PREFIX = "ytsearch1:";

static const char *errorName(ytres::Error error)
{
    switch (error) {
    case ytres::Error::Ok: return "Ok";
    case ytres::Error::Cancelled: return "Cancelled";
    case ytres::Error::Timeout: return "Timeout";
    case ytres::Error::Network: return "Network";
    case ytres::Error::Http: return "Http";
    case ytres::Error::Parse: return "Parse";
    case ytres::Error::Unavailable: return "Unavailable";
    case ytres::Error::AgeRestricted: return "AgeRestricted";
    case ytres::Error::GeoBlocked: return "GeoBlocked";
    case ytres::Error::LoginRequired: return "LoginRequired";
    case ytres::Error::NoFormats: return "NoFormats";
    case ytres::Error::PlayerScript: return "PlayerScript";
    case ytres::Error::BadInput: return "BadInput";
    case ytres::Error::BotCheck: return "BotCheck";
    case ytres::Error::Internal: return "Internal";
    }
    return "Unknown";
}

static void logFailure(const std::string &what, const ytres::Status &status)
{
    if (status.code == ytres::Error::Cancelled) {
        return;
    }
    qDebug().noquote() << QString::fromStdString("ytres could not " + what + ": " + errorName(status.code) + ": "
                                                 + status.message);
}

static void logLine(ytres::LogLevel level, std::string_view text)
{
    const QString line = QString::fromStdString(std::string(text));
    switch (level) {
    case ytres::LogLevel::Debug: qDebug().noquote() << "ytres:" << line; return;
    case ytres::LogLevel::Info: qInfo().noquote() << "ytres:" << line; return;
    case ytres::LogLevel::Warning: qWarning().noquote() << "ytres:" << line; return;
    case ytres::LogLevel::Error: qCritical().noquote() << "ytres:" << line; return;
    }
}

static ytres::Resolver::Options optionsWith(std::shared_ptr<ytres::HttpClient> http)
{
    ytres::Resolver::Options options;
    options.http = std::move(http);
    options.log = logLine;
    return options;
}

YtresResolver::YtresResolver(std::shared_ptr<ytres::HttpClient> http)
    : resolver(optionsWith(std::move(http)))
{
}

std::string YtresResolver::firstVideoId(const std::string &query, const CancelCheck &cancelled)
{
    ytres::Request request;
    request.cancelled = cancelled;
    const ytres::Result<std::vector<ytres::SearchResult>> found = resolver.search(query, SEARCH_RESULTS, request);
    if (!found) {
        logFailure("search for " + query, found.status);
        return {};
    }
    for (const ytres::SearchResult &result : found.value) {
        if (!result.isLive && !result.isUpcoming) {
            return result.videoId;
        }
    }
    qDebug() << "ytres search found no video to play";
    return {};
}

ResolvedMedia YtresResolver::resolveMedia(const std::string &target, const CancelCheck &cancelled)
{
    std::string video = target;
    if (target.rfind(SEARCH_PREFIX, 0) == 0) {
        video = firstVideoId(target.substr(SEARCH_PREFIX.size()), cancelled);
        if (video.empty()) {
            return {};
        }
    }

    ytres::Request request;
    request.cancelled = cancelled;
    const ytres::Result<ytres::VideoInfo> resolved = resolver.resolve(video, request);
    if (!resolved) {
        logFailure("resolve " + target, resolved.status);
        return {};
    }
    const std::optional<ytres::Format> audio = resolved.value.bestAudio();
    if (!audio) {
        qDebug().noquote() << QString::fromStdString("ytres found no audio-only format for " + target);
        return {};
    }

    ResolvedMedia media;
    media.title = resolved.value.title;
    media.webpageUrl = resolved.value.webpageUrl;
    media.directUrl = audio->url;
    return media;
}

PlaylistListing YtresResolver::listPlaylist(const std::string &playlistUrl, size_t maxEntries)
{
    const ytres::Result<ytres::Playlist> list = resolver.playlist(playlistUrl, maxEntries);
    PlaylistListing listing;
    if (!list) {
        logFailure("list " + playlistUrl, list.status);
        listing.timedOut = list.status.code == ytres::Error::Timeout;
        return listing;
    }

    listing.title = list.value.title;
    listing.totalCount = list.value.totalCount;
    for (const ytres::PlaylistEntry &entry : list.value.entries) {
        listing.entries.push_back({ytres::watchUrl(entry.videoId), entry.title});
    }
    return listing;
}
