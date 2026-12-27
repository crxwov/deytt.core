from app.routers.shared import (
    Request,
    StarletteResponse,
    _safe_csv_cell,
    db,
)


def register(app):
    @app.get("/clients/export.csv")
    async def export_clients_csv(r: Request):
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        import csv
        import io

        async with db.connect() as d:
            rows = await (
                await d.execute(
                    "SELECT id, name, type, ip_address, created_at, is_active, tg_id FROM clients ORDER BY created_at DESC"
                )
            ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)

        # Header
        writer.writerow(
            ["ID", "Name", "Type", "IP Address", "Created At", "Active", "TG ID"]
        )

        # Data
        for row in rows:
            writer.writerow([_safe_csv_cell(value) for value in row])

        csv_content = "\ufeff" + output.getvalue()
        output.close()

        return StarletteResponse(
            content=csv_content,
            status_code=200,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=clients_export.csv"},
        )
