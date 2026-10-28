"""The historical Streamlit prototype is superseded by the integrated Vue app.

The original prototype remains in Git history (main commit 12f14ff). It depended
on missing edit_mask and bypassed the shared geometry/provenance contracts.
"""
raise SystemExit(
    "请使用 Vue 联调入口：先在项目根目录运行 python -m workers.start_worker，"
    "再在 frontend 目录运行 npm run dev。详见 docs/platform-integration.md。"
)
