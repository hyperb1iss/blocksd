---
layout: home

hero:
  name: blocksd
  text: Keeps ROLI Blocks alive
  tagline: An open source daemon for Linux, macOS, and Windows that finds your Blocks, keeps them awake, lights them, and changes their settings. No ROLI software needed.
  image:
    light: /brand/mark-light.svg
    dark: /brand/mark.svg
    alt: blocksd logo
  actions:
    - theme: brand
      text: Install
      link: /guide/installation
    - theme: alt
      text: Quick start
      link: /guide/quick-start
    - theme: alt
      text: GitHub
      link: https://github.com/hyperb1iss/blocksd

features:
  - title: Blocks that stay awake
    details: A Block drops out after 5 seconds without a host. The daemon keeps every Block talking, including ones joined magnetically to another.
    link: /protocol/lifecycle
    linkText: Connection lifecycle
  - title: A dashboard for your rig
    details: See your Blocks laid out the way they are on your desk, change their settings, and save presets that return when you plug in.
    link: /guide/web-dashboard
    linkText: Web dashboard
  - title: Light
    details: Paint the Lightpad's 15x15 grid or all 24 LUMI keys from the command line, or stream frames from your own program.
    link: /reference/cli#blocksd-led
    linkText: LED commands
  - title: Touch and buttons
    details: Position, pressure, velocity, and button presses over a WebSocket or a Unix socket.
    link: /reference/api#event-stream
    linkText: Event stream
  - title: LittleFoot programs
    details: Compile and load .littlefoot source onto a Block without ROLI Dashboard.
    link: /guide/programs
    linkText: Load a program
  - title: The protocol, written down
    details: ROLI never documented how Blocks talk. These pages do, down to the bit.
    link: /protocol/
    linkText: Protocol reference
---

<div class="home-dashboard"><img src="/dashboard.png" alt="The dashboard with a Lightpad Block M joined to the left of a LUMI Keys Block" width="2880" height="1800"></div>

<style>
.home-dashboard { padding-top: 48px; }
.home-dashboard img { display: block; width: 100%; height: auto; border: 1px solid var(--vp-c-divider); border-radius: 12px; }
</style>
