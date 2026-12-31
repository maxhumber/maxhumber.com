.PHONY: build preview highlight image

build:
	uv run build.py

preview:
	uv run build.py preview

# regenerate syntax highlighting colours (rarely needed)
highlight:
	uv run build.py highlight > assets/static/highlight.css

# make image IMG=~/Desktop/books_2025.png
image:
	@test -n "$(IMG)" || { echo "usage: make image IMG=path/to/image.png"; exit 1; }
	@test -f "$(IMG)" || { echo "no such file: $(IMG)"; exit 1; }
	@out="input/images/$(basename $(notdir $(IMG))).jpg"; \
	sips -Z 900 -s format jpeg -s formatOptions 85 "$(IMG)" --out "$$out" >/dev/null; \
	echo "$$out  $$(du -h "$(IMG)" | cut -f1) -> $$(du -h "$$out" | cut -f1)"
