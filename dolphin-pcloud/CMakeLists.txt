cmake_minimum_required(VERSION 3.16)
project(pcloud-dolphin LANGUAGES CXX)

find_package(ECM REQUIRED NO_MODULE)
set(CMAKE_MODULE_PATH ${ECM_MODULE_PATH})

find_package(Qt6 REQUIRED COMPONENTS Core)
find_package(KF6 REQUIRED COMPONENTS KIO)

include(KDEInstallDirs6)
include(KDECMakeSettings)
include(KDECompilerSettings NO_POLICY_SCOPE)

set(CMAKE_AUTOMOC ON)

add_library(pcloudoverlay MODULE pcloudoverlay.cpp)
target_link_libraries(pcloudoverlay Qt6::Core KF6::KIOCore)

install(TARGETS pcloudoverlay DESTINATION ${KDE_INSTALL_PLUGINDIR}/kf6/overlayicon)
