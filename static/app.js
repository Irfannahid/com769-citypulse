// CityPulse front end: Leaflet map, near me film strip, trending ribbon and upload.
// Plain JS with Alpine, no build step.

const DEFAULT_CENTRE = [54.5973, -5.9301]; // Belfast, until the browser shares a position

async function fetchJson(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `request failed (${response.status})`);
  return body;
}

// PUT straight to Blob with the SAS link (valet key), progress shown for the video
function putBlob(uploadUrl, blobBody, contentType, onProgress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", uploadUrl);
    request.setRequestHeader("x-ms-blob-type", "BlockBlob");
    request.setRequestHeader("Content-Type", contentType);
    request.upload.onprogress = (event) => event.lengthComputable && onProgress && onProgress((event.loaded / event.total) * 100);
    request.onload = () => (request.status < 300 ? resolve() : reject(new Error(`blob upload failed (${request.status})`)));
    request.onerror = () => reject(new Error("blob upload failed, check storage CORS"));
    request.send(blobBody);
  });
}

// grabs one frame about a second in, so no FFmpeg is needed on the server
function captureThumbnail(videoFile) {
  return new Promise((resolve, reject) => {
    const previewVideo = document.createElement("video");
    previewVideo.muted = true;
    previewVideo.preload = "auto";
    previewVideo.src = URL.createObjectURL(videoFile);
    previewVideo.onloadeddata = () => {
      previewVideo.currentTime = Math.min(1, (previewVideo.duration || 2) / 2);
    };
    previewVideo.onseeked = () => {
      const frameCanvas = document.createElement("canvas");
      const scale = Math.min(1, 640 / previewVideo.videoWidth);
      frameCanvas.width = Math.round(previewVideo.videoWidth * scale);
      frameCanvas.height = Math.round(previewVideo.videoHeight * scale);
      frameCanvas.getContext("2d").drawImage(previewVideo, 0, 0, frameCanvas.width, frameCanvas.height);
      frameCanvas.toBlob((jpegBlob) => {
        URL.revokeObjectURL(previewVideo.src);
        jpegBlob ? resolve(jpegBlob) : reject(new Error("could not capture a thumbnail"));
      }, "image/jpeg", 0.82);
    };
    previewVideo.onerror = () => reject(new Error("this video format cannot be read by the browser"));
  });
}

function cityPulse() {
  return {
    cities: [],
    user: { signedIn: false },
    selectedCity: "belfast",
    trending: [],
    trendingCityName: "",
    strip: [],
    clipsById: {},
    map: null,
    pinLayer: null,
    here: null,
    statusLine: "Loading clips",
    playerClip: null,
    titleLanguage: "en",
    comments: [],
    newComment: "",
    uploadOpen: false,
    uploadBusy: false,
    uploadProgress: 0,
    uploadMessage: "",
    uploadForm: { title: "", city: "belfast", credit: "", useMyPosition: false },
    buildCommit: "",

    async start() {
      this.map = L.map("map", { zoomControl: true }).setView(DEFAULT_CENTRE, 4);
      // OSM tile policy needs the visible attribution
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 18,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(this.map);
      this.pinLayer = L.layerGroup().addTo(this.map);

      const [cityList, me, health] = await Promise.all([
        fetchJson("/api/cities"),
        fetchJson("/api/me").catch(() => ({ signedIn: false })),
        fetchJson("/api/health").catch(() => ({})),
      ]);
      this.cities = cityList.cities;
      this.user = me;
      this.buildCommit = `${health.stage || ""} ${String(health.commit || "").slice(0, 7)}`;
      await Promise.all([this.loadFeed(), this.loadTrending()]);
    },

    remember(clips) {
      clips.forEach((clip) => (this.clipsById[clip.id] = { ...this.clipsById[clip.id], ...clip }));
    },

    drawPins(clips) {
      this.pinLayer.clearLayers();
      clips.forEach((clip) => {
        const [longitude, latitude] = clip.location.coordinates;
        L.circleMarker([latitude, longitude], { radius: 8, color: "#5E8C8A", fillColor: "#A67C52", fillOpacity: 0.9 })
          .bindTooltip(this.displayTitle(clip))
          .on("click", () => this.openClip(clip.id))
          .addTo(this.pinLayer);
      });
    },

    async loadFeed() {
      const feed = await fetchJson("/api/feed");
      this.remember(feed.clips);
      this.strip = feed.clips;
      this.drawPins(feed.clips);
      this.statusLine = `${feed.clips.length} latest clips. Press Near me to sort by distance.`;
    },

    useMyLocation() {
      if (!navigator.geolocation) return this.loadNear(DEFAULT_CENTRE[0], DEFAULT_CENTRE[1]);
      this.statusLine = "Finding your position";
      navigator.geolocation.getCurrentPosition(
        (position) => this.loadNear(position.coords.latitude, position.coords.longitude),
        () => this.loadNear(DEFAULT_CENTRE[0], DEFAULT_CENTRE[1]),
        { timeout: 8000 }
      );
    },

    async loadNear(latitude, longitude) {
      this.here = { latitude, longitude };
      const near = await fetchJson(`/api/near?lat=${latitude}&lon=${longitude}`);
      this.remember(near.clips);
      this.strip = near.clips;
      this.drawPins(near.clips);
      this.map.setView([latitude, longitude], 5);
      L.circle([latitude, longitude], { radius: 20000, color: "#C9822B" }).addTo(this.pinLayer);
      this.statusLine = `${near.clips.length} clips sorted by distance from you`;
    },

    async loadTrending() {
      const trendingBody = await fetchJson(`/api/trending?city=${this.selectedCity}`);
      this.trending = trendingBody.topClips;
      this.trendingCityName = trendingBody.cityName;
      this.remember(trendingBody.topClips);
    },

    displayTitle(clip) {
      if (!clip) return "";
      const translations = clip.titleTranslations || {};
      return this.titleLanguage !== "en" && translations[this.titleLanguage] ? translations[this.titleLanguage] : clip.title;
    },

    async openClip(clipId) {
      let clip = this.clipsById[clipId];
      // trending chips carry only a summary, the full clip comes from the feed
      if (!clip || !clip.videoUrl) {
        const feed = await fetchJson("/api/feed");
        this.remember(feed.clips);
        clip = this.clipsById[clipId];
      }
      if (!clip) return;
      this.playerClip = clip;
      const commentList = await fetchJson(`/api/clips/${clip.city || this.selectedCity}/${clip.id}/comments`);
      this.comments = commentList.comments;
    },

    closeClip() {
      this.$refs.player && this.$refs.player.pause();
      this.playerClip = null;
      this.comments = [];
    },

    async likeClip() {
      const clip = this.playerClip;
      const likeResult = await fetchJson(`/api/clips/${clip.city}/${clip.id}/like`, { method: "POST" });
      if (likeResult.likeCount !== undefined) clip.likeCount = likeResult.likeCount;
    },

    async postComment() {
      const clip = this.playerClip;
      const savedComment = await fetchJson(`/api/clips/${clip.city}/${clip.id}/comments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: this.newComment }),
      });
      this.comments.unshift(savedComment);
      this.newComment = "";
    },

    async currentPosition() {
      return new Promise((resolve) =>
        navigator.geolocation.getCurrentPosition((position) => resolve(position.coords), () => resolve(null), { timeout: 8000 })
      );
    },

    async uploadClip() {
      const videoFile = this.$refs.videoFile.files[0];
      if (!videoFile) return;
      this.uploadBusy = true;
      this.uploadProgress = 0;
      try {
        this.uploadMessage = "Capturing a thumbnail";
        const thumbnailBlob = await captureThumbnail(videoFile);
        const links = await fetchJson("/api/upload-url", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fileName: videoFile.name }),
        });
        this.uploadMessage = "Uploading to Blob storage";
        await putBlob(links.videoUploadUrl, videoFile, videoFile.type || "video/mp4", (percent) => (this.uploadProgress = percent));
        await putBlob(links.thumbUploadUrl, thumbnailBlob, "image/jpeg");

        const clipMetadata = { ...this.uploadForm, videoBlob: links.videoBlob, thumbBlob: links.thumbBlob };
        if (this.uploadForm.useMyPosition) {
          const coords = await this.currentPosition();
          if (coords) Object.assign(clipMetadata, { lat: coords.latitude, lon: coords.longitude });
        }
        this.uploadMessage = "Checking the thumbnail and translating the title";
        const savedClip = await fetchJson("/api/clips", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(clipMetadata),
        });
        this.uploadMessage = savedClip.visible ? `Saved. Tags: ${savedClip.tags.join(", ") || "none"}` : "Saved but hidden by moderation";
        this.uploadForm.title = "";
        await this.loadFeed();
        // the change feed needs a moment before the read model catches up
        setTimeout(() => this.loadTrending(), 4000);
      } catch (uploadError) {
        this.uploadMessage = uploadError.message;
      } finally {
        this.uploadBusy = false;
      }
    },
  };
}
