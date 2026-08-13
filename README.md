# Desktop-side Mobile Companion patch

Drop these three files into "TRZX render queue V.0.8_SC/":

- core/mobile_companion.py       (already existed - backend: pairing, WebSocket
                                   server, snapshot builder, thumbnail resizer)
- ui/main_window.py              (already existed - wires the companion server
                                   into the render queue signals)
- ui/dialogs/mobile_companion_dialog.py   (NEW - this was the one missing piece:
                                   main_window.py imports MobileCompanionDialog,
                                   but the file did not exist yet in the shipped
                                   build, so the app could not have started with
                                   Mobile Companion wired in as-is)

Nothing in core/mobile_companion.py or ui/main_window.py was changed - they
were already complete. Only the missing dialog was added, and it only calls
existing PairingManager / CompanionServer methods (generate_code,
code_status, list_devices, disconnect_device, connected_device_ids,
disconnect_device_now) - no new wire messages, no protocol changes.

## Also required
`pip install websockets` - core/mobile_companion.py's CompanionServer needs
the `websockets` package (not currently in requirements.txt) to actually
open the socket. Add it there for a repeatable build:

    websockets>=12.0
