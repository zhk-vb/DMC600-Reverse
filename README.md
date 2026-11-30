# FNIRSI DMC-600 BLE Dashboard

[简体中文](README.zh-CN.md)

An independent Windows dashboard and command-line recorder for the FNIRSI DMC-600 clamp meter. It reads the meter over Bluetooth LE and displays measurements, ranges, HOLD status, Min/Max and time trends.

## Download for Windows

Download the Windows x64 ZIP from the [latest GitHub Release](https://github.com/zhk-vb/DMC600-Reverse/releases/latest). Extract the whole folder, open `DMC600-Reverse-Windows-x64.exe`, and choose English or Simplified Chinese. Keep the `_internal` folder beside the EXE. Python does not need to be installed. Select **Play demo** to try the dashboard without a meter.

## Run from source

Use Windows with Bluetooth LE and Python 3.10 or later with Tk installed. From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python src/meter_dashboard.py --language en
```

Turn on the meter and disconnect it from the phone app. The dashboard auto-connects when it finds one DMC-600. When it finds multiple meters, choose a device by name and Bluetooth ID. To preview the dashboard without a meter:

```powershell
.venv\Scripts\python src/meter_dashboard.py --language en --replay samples/demo.csv
```

## Recording and MDA

Use **Save last 60 s** for a snapshot or **Start recording** for continuous capture. Select CSV for dashboard playback or **ASCII / MDA** for direct ETAS measurement text export (`.ascii` or `.dxl`). Exported voltage, current and power use V, A and W. Timestamps reflect Bluetooth receipt on the PC; use a common event to align with separately recorded ECU data.

The plot defaults to a 30-second window and automatic Y-axis scaling. The BLE query interval defaults to 500 ms and can also be set to 200 ms.

## Live measurements in INCA

Connect the meter and select **Start INCA output**. On first setup, select **Export INCA A2L** to save the device description, then assign the A2L project to a separate Ethernet XCP device at `127.0.0.1:15555` over TCP. Select the `DMC600_*` channels. The dashboard shares its BLE connection with INCA. INCA offers 200 ms and 500 ms rasters, with 500 ms as the A2L default. The dashboard's BLE query interval is set separately.

The dashboard publishes live samples. When the dashboard is disconnected or playing a recording, INCA receives invalid status and missing values. Stop any standalone bridge using port 15555 before starting dashboard output.

## Build the Windows EXE

From a Windows x64 development environment with the dependencies installed:

```powershell
.venv\Scripts\python -m pip install pyinstaller==6.22.3
.\tools\build_windows.ps1 -Python .venv\Scripts\python.exe -DirectoryPackage
```

The build writes `dist/DMC600-Reverse-Windows-x64.zip` and includes the demo recording.

## Verification

```powershell
.venv\Scripts\python tools/verify.py
```

The included trace contains generated measurements for 14 modes. See the [protocol notes](docs/PROTOCOL.md) and [firmware findings](docs/FIRMWARE_V1.0.19.md) for what has been verified on the meter.

[MIT License](LICENSE). This project is independent of FNIRSI and ETAS.
