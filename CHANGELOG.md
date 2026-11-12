# Changelog

## 1.2.0

- Reliable IPC sessions: every action opens a fresh connection bound to the
  launching editor, retries only reads (busy editor, dropped connection, at most
  three attempts with a 10 s timeout) and never replays a write.
- Writes run inside one commit; a failure cancels it and reports clearly when
  rollback cannot be confirmed.
- Selected vias are filtered by KiCad before decoding, so other selected items
  can no longer break an action.
- Busy-editor, wrong-instance and missing-API errors explain what to do, and a
  message box shows them on Windows where KiCad hides plugin output.
- Bounded diagnostic log (`KiCadPOFV/pofv.log`) and a read-only `--check` mode.
- Upgrading from a manual install: delete `Documents/KiCad/10.0/plugins/pofv_via_3d`
  and restart KiCad before installing the Plugin Manager zip.
- Repository restructured as a KiCad Plugin Manager package with reproducible
  release builds, schema-validated metadata and CI.

## 1.1.1

- Marker actions: draw or remove a disc over each via on `User.Eco1` /
  `B.Adhesive` so vias stay visible on pours in the 3D viewer.

## 1.0.0

- Make selected vias (or all vias) filled, capped and tented in one undo step,
  and return filling and capping to the board default.
