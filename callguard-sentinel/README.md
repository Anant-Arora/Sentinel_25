# CallGuard web client

Follow the [root setup](../README.md). The current entry point is [App.tsx](src/App.tsx). [live.ts](src/live.ts) manages WebRTC, relay fallback and audio processing. Vite proxies the local API and WebSocket to port 8000 during development. Rebuild the UI before starting the packaged server.

LegacyApp and the original backend directory preserve the hackathon code and are outside the running v2 application.
