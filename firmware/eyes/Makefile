# make         builds and opens the Mac viewer (needs `brew install sdl2`)
# make flash   puts the face on the small board (XIAO) and opens its serial console
# make flash BOARD=devkitc   does the same for the big one
BOARD = xiao
IMGUI = build/imgui
FACE = src/face.cpp src/expressions.cpp src/draw_eye.cpp
IMGUI_SOURCES = $(addprefix $(IMGUI)/, imgui.cpp imgui_draw.cpp imgui_tables.cpp imgui_widgets.cpp \
	backends/imgui_impl_sdl2.cpp backends/imgui_impl_sdlrenderer2.cpp)

view: build/viewer
	./build/viewer

build/viewer: viewer/viewer.cpp $(FACE) src/face.h | $(IMGUI)
	clang++ -std=c++17 -O2 -Wall -Isrc -I$(IMGUI) -I$(IMGUI)/backends $(shell sdl2-config --cflags) \
		viewer/viewer.cpp $(FACE) $(IMGUI_SOURCES) $(shell sdl2-config --libs) -o $@

$(IMGUI):
	git clone --quiet --depth 1 --branch v1.93.1 https://github.com/ocornut/imgui $@

flash:
	uvx platformio run --environment $(BOARD) --target upload --target monitor

.PHONY: view flash
