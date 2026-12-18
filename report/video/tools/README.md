# Re-rendering the AgriSense product video

The video is `../index.html` (an 80 s animation, 1920×1080, 30 fps). Edit text, colours or timing there,
then rebuild with Google Chrome and Node.js 22+ (no other installs needed):

```bash
cd report/video/tools
node render.mjs frames ../index.html frames 0 2400        # about 4 min (or split into 3 ranges and run in parallel)
node encode.mjs ../agrisense_promo.mp4 ../agrisense_promo_no_music.mp4
rm -rf frames
```

`node render.mjs preview ../index.html preview 10 30 50` saves single frames (PNG) at those seconds, for checking edits.
The soundtrack is generated in `encode.html` (Web Audio, no samples), so it is free to use.
`mp4-muxer.js` is the MIT-licensed mp4-muxer 5.2.2 library.
