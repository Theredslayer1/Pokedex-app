[app]
title = Offline Pokedex
package.name = offlinepokedex
package.domain = org.example

source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json,ogg,wav,mp3,m4a
source.include_patterns = offline_pokedex.json,pokedex.png,dex_sprites/*,Cries/*

version = 0.1
requirements = python3,kivy,pyjnius,pillow
orientation = portrait,landscape 
fullscreen = 0
Android.permissions = CAMERA

android.permissions =
android.api = 33
android.minapi = 21
android.ndk = 25b
android.build_tools_version = 33.0.2
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
