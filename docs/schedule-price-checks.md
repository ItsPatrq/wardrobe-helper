# Scheduling daily price checks

`uv run wardrobe refresh-prices` checks every tracked product and prints price drops.

## macOS (launchd)

Save as `~/Library/LaunchAgents/local.wardrobe-helper.refresh-prices.plist`, replacing
`/path/to/wardrobe-helper` and the `uv` path (`which uv`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>local.wardrobe-helper.refresh-prices</string>
  <key>ProgramArguments</key>
  <array><string>/usr/local/bin/uv</string><string>run</string><string>wardrobe</string><string>refresh-prices</string></array>
  <key>WorkingDirectory</key><string>/path/to/wardrobe-helper</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>/path/to/wardrobe-helper/data/refresh-prices.log</string>
  <key>StandardErrorPath</key><string>/path/to/wardrobe-helper/data/refresh-prices.log</string>
</dict>
</plist>
```

Then `launchctl load ~/Library/LaunchAgents/local.wardrobe-helper.refresh-prices.plist`.

## Linux (cron)

```
0 9 * * * cd /path/to/wardrobe-helper && uv run wardrobe refresh-prices >> data/refresh-prices.log 2>&1
```
