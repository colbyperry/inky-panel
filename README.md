# inky-panel

A color e-ink panel that shows weather and calendars by default, and album art while a Sonos speaker is playing.

Built for a Raspberry Pi Zero 2 W with a Pimoroni Inky Impression 7.3" (Spectra 6, 800x480), mounted vertically.

## How it works

- Home Assistant publishes the forecast and speaker state over MQTT (`homeassistant/automation.json`).
- The Pi downloads calendars directly from ICS links every 15 minutes, and album art from Home Assistant.
- The screen redraws only when the image would change.
- Album art appears after an album has played for `settle_seconds`, and leaves `linger_seconds` after a pause or stop.
- Today's events get priority. Tomorrow's use whatever rows are left.
- MQTT discovery adds a Refresh button, last-updated time and current view to Home Assistant.

## Install on the Pi

Enable SPI and I2C, and add `dtoverlay=spi0-0cs` to `/boot/firmware/config.txt`. The service file assumes user `colby` and `/home/colby/inky-panel`.

```sh
cd ~/inky-panel
python3 -m venv venv
TMPDIR=$PWD venv/bin/pip install --no-cache-dir -r requirements.txt   # takes several minutes
cp config.example.json config.json && chmod 600 config.json            # then fill it in
sudo cp inky-panel.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now inky-panel
```

`config.json` holds private calendar links and the MQTT password. It is ignored by git; do not commit it.

In Home Assistant, add a login for the Pi to the MQTT broker, then create an automation from `homeassistant/automation.json`, changing the speaker and weather entities to match yours.

## Test

```sh
python3 test_panel.py
```

`venv/bin/python panel.py --render DIR` draws both screens to PNG files without touching the panel. It reads `DIR/sample.json`:

```json
{"weather": {"days": [{"condition": "cloudy", "high": 56, "low": 53, "precip": 0.5}]},
 "media": {"state": "playing", "album": "Album", "artist": "Artist", "art": "/path/or/url.jpg"}}
```

## Logs

```sh
journalctl -u inky-panel -f
```

## Fonts

Noto Sans; see `fonts/LICENSE.txt`.
