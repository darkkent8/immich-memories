---
title: "TrueNAS: scheduled recaps"
---

# TrueNAS: scheduled recaps

This page sets up Immich Memories on TrueNAS SCALE 24.10 or newer to film last month and last year on its own, upload the films to an Immich album, and encode on an NVIDIA GPU. It uses the files in `deploy/truenas/`: `immich-memories-recap.yaml` (the app) and `config.example.yaml` (the settings).

The project has not tested NVENC on a Quadro P620. Pascal cards support NVENC for H.264 and HEVC, and the encoder is only chosen if a one-frame test encode works, so the worst case is x264 on the CPU. For the plain install, see [TrueNAS](truenas.md).

## 1. Get the image onto the server

The compose file uses `immich-memories-recap:local` and never pulls. Build it on another machine for `linux/amd64`, then load it on the NAS:

```bash
docker buildx build --platform linux/amd64 --build-arg APP_VERSION=0+local \
  -t immich-memories-recap:local -f docker/Dockerfile . --load
docker save immich-memories-recap:local | gzip > immich-memories-recap.tar.gz
scp immich-memories-recap.tar.gz admin@your-truenas-ip:/mnt/tank/
```

In **System → Shell** on the NAS:

```bash
sudo docker load -i /mnt/tank/immich-memories-recap.tar.gz
```

To use a private registry instead, push the image there, set `image:` to that tag and delete the `pull_policy` line.

## 2. Create the datasets

In **Datasets → Add Dataset**, with the preset **Apps**, create `immich-memories` and five children: `config`, `cache`, `models`, `music`, `output`. Use **Edit Permissions** on each child to give UID and GID 1000 modify access. Do not change permissions on the whole pool.

The **Apps** preset puts an ACL on each dataset that grants access to the group and to others. The app refuses its scratch folder then, with `is not a private directory (group/other access)`. Either create the datasets with the **Generic** preset, or strip the ACL from `config`, `cache`, `models` and `output` and make them private to UID and GID 1000. In **System → Shell**, once per dataset:

```bash
sudo midclt call -job filesystem.setperm '{"path": "/mnt/tank/immich-memories/config", "mode": "700", "uid": 1000, "gid": 1000, "options": {"stripacl": true, "recursive": true}}'
```

The `music` dataset stays as it is. UID 1000 only needs to read it.

## 3. Add music

Copy tracks into the `music` dataset over an SMB share or by copying. Loose files work, or one subfolder per mood. Beat sync needs your own tracks.

## 4. Add the config

Copy `deploy/truenas/config.example.yaml` into the `config` dataset and name it `config.yaml`. It schedules a monthly and a yearly recap, with landscape and portrait films, and turns the daily memories off. The daily timer reads `daily_at` in the container's time zone, which the compose file sets with `TZ`. The monthly recap fires on the 1st and is retried each day until it is made. The yearly recap fires in January.

The file is read with your API key in the environment, so keep it private to the app user. In **System → Shell**:

```bash
sudo chown 1000:1000 /mnt/tank/immich-memories/config/config.yaml
sudo chmod 600 /mnt/tank/immich-memories/config/config.yaml
```

People and schedules can also be set up on the app's **Recaps** page instead of in the YAML file.

## 5. Enable the NVIDIA driver

In **Apps → Configuration → Settings**, choose **Install NVIDIA Drivers** (24.10), then confirm with `nvidia-smi` in **System → Shell**. Encoding needs little video memory, so the 2 GB of a P620 is enough. Analysis runs on the CPU in the Basic tier.

Without an NVIDIA GPU, delete the `devices` block and the two `NVIDIA_*` variables from the compose file.

## 6. Create the Immich API key

In Immich, open **Account Settings → API Keys → New API Key** and grant these permissions:

- Read: `user.read`, `asset.read`, `asset.statistics`, `asset.view`, `asset.download`, `face.read`, `person.read`, `person.statistics`, `album.read`, `map.search`
- Upload and albums: `asset.upload`, `tag.create`, `tag.asset`, `album.create`, `albumAsset.create`

`asset.delete` is optional; with it, a re-made film can replace the previous one. Without it the previous film is kept.

## 7. Install the app

Open **Apps → Discover → ⋮ → Install via YAML**, name it `immich-memories-recap`, and paste `immich-memories-recap.yaml` after replacing the placeholders:

- `IMMICH_URL`: your Immich address. The TrueNAS Immich app listens on port 30041 by default.
- `IMMICH_API_KEY`: the key from step 6.
- `IMMICH_MEMORIES_SECRET_KEY`: the output of `openssl rand -hex 32`.
- `IMMICH_MEMORIES_AUTH_USERNAME` and `IMMICH_MEMORIES_AUTH_PASSWORD`: required, because the port is open to your network.
- The `/mnt/tank/immich-memories/` paths, if your pool is not named `tank`.

## 8. Check the logs

Open **Apps → Installed → immich-memories-recap → Workloads → Logs**. On each start the app first fetches its models into the `models` dataset (about 110 MB, a few minutes the first time, `models: 3/3 music` when done), then logs `Uvicorn running on http://0.0.0.0:8080`. If `daily_at` has already passed that day, the daily run starts right away; otherwise it waits for `daily_at`. Each run logs one `Recap <job> <period> <orientation>: <status>` line per film it owes, then `In-process automation: ...` with the outcome. A status of `failed` is retried on the next daily run.

## 9. Run it by hand

Open **Workloads → Shell** and run:

```bash
immich-memories preflight
immich-memories auto recap --as-of 2025-08-01 --dry-run
immich-memories auto recap --job monthly    # renders and uploads for real
immich-memories auto run
```

`--dry-run` lists what would be made without rendering.

## 10. Check that NVENC is used

When a render uses the GPU, the log contains `Using hardware encoder: h264_nvenc` (or `hevc_nvenc`). While it runs, `nvidia-smi` on the NAS lists the process. If the log shows `libx264` instead, run `nvidia-smi` inside the container shell to check that the GPU is visible.
