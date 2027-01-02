"""DPR approval: an engineer sends a proposal with its PDF, an administrator approves or rejects it. The steps are the
'dpr_approval' workflow; this file keeps the proposal itself, which the database refuses to change after sending."""

from __future__ import annotations

from .workflow import WorkflowError, WorkflowRepo


class DprRepo:
    def __init__(self, conn):
        self.conn = conn

    def send(self, title: str, purpose: str, cost: float | None, site_code: str | None, file: dict, actor: str) -> str:
        """Store the proposal and put it in front of the administrators. Returns the workflow id."""
        if file["content_type"] != "application/pdf":
            raise WorkflowError("The DPR must be a PDF")
        with self.conn.transaction():
            site = None
            if site_code:
                site = self.conn.execute("select id from wg.site where code = %s", (site_code,)).fetchone()
                if site is None:
                    raise LookupError("Site not found")
            w = WorkflowRepo(self.conn).start("dpr_approval", title, None, actor)
            self.conn.execute(
                "insert into wg.dpr(workflow_id, tenant_id, site_id, purpose, estimated_cost, filename, size_bytes, sha256, scan_status, data, created_by)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (w["id"], w["tenant_id"], site and site["id"], purpose, cost, file["filename"], len(file["data"]), file["sha256"],
                 file["scan_status"], file["data"], actor))
        return str(w["id"])

    def detail(self, workflow_id) -> dict | None:
        return self.conn.execute(
            "select d.purpose, d.estimated_cost::float8 as estimated_cost, d.filename, d.size_bytes, s.name as site_name"
            " from wg.dpr d left join wg.site s on s.id = d.site_id where d.workflow_id = %s", (workflow_id,)).fetchone()

    def file(self, ref: str) -> dict | None:
        return self.conn.execute(
            "select d.filename, d.content_type, d.sha256, d.data from wg.dpr d join wg.workflow_instance w on w.id = d.workflow_id"
            " where w.ref = %s", (ref,)).fetchone()
