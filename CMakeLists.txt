cmake_minimum_required(VERSION 3.14)

project(discord_bot LANGUAGES CXX)

set(CMAKE_AUTOUIC ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
find_package(Qt${QT_VERSION_MAJOR} REQUIRED COMPONENTS Core)
find_package(FFmpeg REQUIRED)

add_library(dpp SHARED IMPORTED)
set_target_properties(dpp PROPERTIES
    IMPORTED_LOCATION "${CMAKE_SOURCE_DIR}/../libdpp-10.1.6-win64-debug-vs2022/bin/dpp.dll"
    IMPORTED_IMPLIB   "${CMAKE_SOURCE_DIR}/../libdpp-10.1.6-win64-debug-vs2022/lib/dpp-10.1/dpp.lib"
)

target_include_directories(dpp INTERFACE
    "${CMAKE_SOURCE_DIR}/../libdpp-10.1.6-win64-debug-vs2022/include/dpp-10.1"
)

# ytres resolves YouTube in this process. It is built from its checkout
# next to this repository, as dpp is taken from its package there.
function(add_ytres)
    # No Qt code in there, and its tests are not this build's.
    set(CMAKE_AUTOMOC OFF)
    set(CMAKE_AUTOUIC OFF)
    set(CMAKE_AUTORCC OFF)
    set(YTRES_TESTS OFF)
    # It asks for /W4 itself; beside CMake's /W3, cl warns on every file.
    string(REPLACE "/W3" "" CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS}")
    add_subdirectory("${CMAKE_SOURCE_DIR}/../yt-dlp-resolver" ytres EXCLUDE_FROM_ALL)
endfunction()
add_ytres()

add_executable(discord_bot
  main.cpp
  # token.json
  TokenReader.h
  TokenReader.cpp
  CtrlMainServer.h
  CtrlMainServer.cpp
  Commands/ICommand.h
  Commands/ICommand.cpp
  Commands/Command.h
  Commands/Command.cpp
  Commands/JoinCommand.h
  Commands/JoinCommand.cpp
  Commands/CommandHandler.h
  Commands/CommandHandler.cpp
  Commands/LeaveCommand.h Commands/LeaveCommand.cpp
  Commands/StopCommand.h Commands/StopCommand.cpp
  Commands/SkipCommand.h Commands/SkipCommand.cpp
  Commands/QueueCommand.h Commands/QueueCommand.cpp
  Commands/QueueText.h Commands/QueueText.cpp
  Commands/NowPlayingCommand.h Commands/NowPlayingCommand.cpp
  Commands/NowPlayingLine.h Commands/NowPlayingLine.cpp
  Commands/PlayCommand.h Commands/PlayCommand.cpp

  Runner/IProcessRunner.h
  Runner/WindowsCommandLine.h Runner/WindowsCommandLine.cpp
  Runner/WindowsProcessRunner.h Runner/WindowsProcessRunner.cpp
  Resolver/IMediaResolver.h
  Resolver/YtDlpResolver.h Resolver/YtDlpResolver.cpp
  Resolver/FallbackResolver.h Resolver/FallbackResolver.cpp
  Resolver/YtresResolver.h Resolver/YtresResolver.cpp
  Playback/PlaybackController.h Playback/PlaybackController.cpp
  VoiceConnector.h VoiceConnector.cpp
  VoiceRejoiner.h VoiceRejoiner.cpp
  VoiceLeaver.h VoiceLeaver.cpp
  EmptyRoomClock.h EmptyRoomClock.cpp
  Messages.h
  Commands/PauseCommand.h Commands/PauseCommand.cpp
  Commands/ResumeCommand.h Commands/ResumeCommand.cpp
  Commands/LoopCommand.h Commands/LoopCommand.cpp
  Commands/ForwardCommand.h Commands/ForwardCommand.cpp
  Commands/RewindCommand.h Commands/RewindCommand.cpp
  Commands/SeekCommand.h Commands/SeekCommand.cpp
  Commands/PlaylistCommand.h Commands/PlaylistCommand.cpp
  Commands/ShuffleCommand.h Commands/ShuffleCommand.cpp
  Commands/RemoveCommand.h Commands/RemoveCommand.cpp
  Commands/ReplayCommand.h Commands/ReplayCommand.cpp
  Commands/ButtonRouter.h Commands/ButtonRouter.cpp
  Playback/PcmResampler.h Playback/PcmResampler.cpp
  Helpers/Labels.h Helpers/Labels.cpp
  Helpers/TimeText.h Helpers/TimeText.cpp
  Helpers/Log.h Helpers/Log.cpp
  Helpers/YoutubeInput.h Helpers/YoutubeInput.cpp
  Helpers/PlaybackButtons.h Helpers/PlaybackButtons.cpp
  Helpers/Interactions.h Helpers/Interactions.cpp
  Helpers/PlayingPanel.h Helpers/PlayingPanel.cpp
  Playback/ResolverWorker.h Playback/ResolverWorker.cpp
  Playback/SongPlayer.h Playback/SongPlayer.cpp
  Playback/VoiceDrainWatchdog.h Playback/VoiceDrainWatchdog.cpp
  Playback/FailureStreak.h Playback/FailureStreak.cpp
  Playback/QueueEdit.h Playback/QueueEdit.cpp
  Playback/Song.h
  Playback/ChunkedSource.h Playback/ChunkedSource.cpp
  Playback/PcmBuffer.h Playback/PcmBuffer.cpp
  Playback/SenderWorker.h Playback/SenderWorker.cpp
  Playback/DecoderWorker.h Playback/DecoderWorker.cpp
)

target_include_directories(discord_bot PRIVATE "${CMAKE_SOURCE_DIR}")
target_include_directories(discord_bot PRIVATE "${CMAKE_SOURCE_DIR}/Commands")
target_include_directories(discord_bot PRIVATE "${CMAKE_SOURCE_DIR}/Helpers")
target_include_directories(discord_bot PRIVATE "${CMAKE_SOURCE_DIR}/Playback")
target_include_directories(discord_bot PRIVATE "${CMAKE_SOURCE_DIR}/Runner")
target_include_directories(discord_bot PRIVATE "${CMAKE_SOURCE_DIR}/Resolver")
target_include_directories(discord_bot PRIVATE
    ${FFMPEG_INCLUDE_DIRS}
    "C:/vcpkg/installed/x64-windows/include"
)

target_link_libraries(discord_bot Qt${QT_VERSION_MAJOR}::Core dpp ytres winmm)

# A function that can fall off its end without returning is a bug, not a warning.
target_compile_options(discord_bot PRIVATE /we4715)
target_link_libraries(discord_bot
    FFmpeg::avcodec
    FFmpeg::avformat
    FFmpeg::avutil
    swresample
)

# Keep the runtime pieces next to the exe: the freshly matching dpp.dll
# (a stale copy once meant silently running an old DPP) and the CA bundle
# OpenSSL needs for certificate verification on Windows.
add_custom_command(TARGET discord_bot POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "$<TARGET_FILE:dpp>"
        "${CMAKE_SOURCE_DIR}/cacert.pem"
        "$<TARGET_FILE_DIR:discord_bot>"
)

include(GNUInstallDirs)
install(TARGETS discord_bot
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
)

option(DISCORD_BOT_TESTS "Build the tests" ON)
if(DISCORD_BOT_TESTS)
    enable_testing()
    add_subdirectory(tests)
endif()
