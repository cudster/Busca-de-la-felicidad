set -e
mkdir -p tmp_preview/frames
for f in assets/reels/2099-01-*.mp4; do
  id=$(basename "$f" .mp4)
  ffmpeg -v error -y -ss 0.3 -i "$f" -frames:v 1 -vf scale=360:-2 /tmp/a.jpg
  ffmpeg -v error -y -ss 9.6 -i "$f" -frames:v 1 -vf scale=360:-2 /tmp/b.jpg
  ffmpeg -v error -y -i /tmp/a.jpg -i /tmp/b.jpg -filter_complex hstack "tmp_preview/frames/$id.jpg"
done
ls tmp_preview/frames
