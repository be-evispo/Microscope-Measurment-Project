"""ReportLab Formal Dimensional QC Inspection PDF Report Generator (v1.2.0 Section 14)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from core.inspection.inspection_engine import InspectionEngine
from core.inspection.inspection_models import (
    AttemptSelectionStatus,
    EvaluationResult,
    InspectionSessionStatus,
)


class InspectionPdfExporter:
    """Generates formal A4 dimensional QC inspection reports for single-part and batch inspections."""

    @classmethod
    def export_batch_report(
        cls,
        file_path: str | Path,
        engine: InspectionEngine,
        batch_id: str,
        *,
        decimals: int = 3,
    ) -> Path:
        dest = Path(file_path)
        if dest.suffix.lower() != ".pdf":
            dest = dest.with_suffix(".pdf")
        dest.parent.mkdir(parents=True, exist_ok=True)

        batch = engine.get_batch(batch_id)
        if batch is None:
            raise KeyError(f"InspectionBatch '{batch_id}' not found.")
        ver = engine.get_version(batch.profile_version_id)
        if ver is None:
            raise KeyError(f"ProfileVersion '{batch.profile_version_id}' not found.")
        prof = engine.get_profile(ver.profile_id)
        samples = engine.list_samples(batch.id)
        batch_summary = engine.summarize_batch(batch.id)

        doc = SimpleDocTemplate(
            str(dest),
            pagesize=A4,
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=14 * mm,
            bottomMargin=14 * mm,
            title=f"QC Dimensional Inspection Report — {batch.batch_number}",
            author=batch.created_by or "MicroMeasure QC",
        )

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "QCTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=19,
            textColor=colors.HexColor("#0F172A"),
            spaceAfter=3,
        )
        sub_style = ParagraphStyle(
            "QCSub",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#475569"),
            spaceAfter=8,
        )
        sec_style = ParagraphStyle(
            "QCSec",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=14,
            textColor=colors.HexColor("#0284C7"),
            spaceBefore=8,
            spaceAfter=4,
        )
        body_style = ParagraphStyle(
            "QCBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            textColor=colors.HexColor("#1E293B"),
        )

        story: list[object] = []

        # 1. Report Header
        story.append(Paragraph("Dimensional QC Inspection Report", title_style))
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        story.append(
            Paragraph(
                f"MicroMeasure QC Platform | Generated: {ts} | Batch Overall Result: "
                f"<b>{batch_summary.overall_result.value}</b>",
                sub_style,
            )
        )

        # 2. Inspection Identification, Product/Batch Info, & Specification Reference
        story.append(Paragraph("1. Inspection, Batch & Specification Reference", sec_style))
        spec_str = (
            f"{prof.profile_code} — {prof.profile_name} (v{ver.version_number})"
            if prof
            else f"v{ver.version_number}"
        )
        id_rows = [
            ["Batch Number:", batch.batch_number, "Batch ID:", batch.id],
            ["Product Name:", batch.product_name or "—", "Lot Number:", batch.lot_number or "—"],
            ["Specification:", spec_str, "Sample Count:", str(batch_summary.total_samples)],
            [
                "Inspector:",
                batch.created_by,
                "Batch Status:",
                f"{batch_summary.overall_result.value} "
                f"({batch_summary.passed_samples} PASS / {batch_summary.failed_samples} FAIL / "
                f"{batch_summary.incomplete_samples} INCOMPLETE)",
            ],
        ]
        t_id = Table(id_rows, colWidths=[30 * mm, 60 * mm, 32 * mm, 60 * mm])
        t_id.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                    ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.0),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        story.append(t_id)
        story.append(Spacer(1, 3 * mm))

        # 3. Sample Summary Table
        story.append(Paragraph("2. Sample Summary", sec_style))
        samp_headers = ["Sample #", "Serial Number", "Session Status", "Req/Done", "Pass", "Fail", "Pending", "Overall"]
        samp_rows: list[list[str]] = [samp_headers]
        cal_refs_seen: dict[str, str] = {}
        reviewer_names: list[str] = []
        session_statuses: list[str] = []

        for samp in samples:
            sess = engine.get_session_for_sample(samp.id)
            if sess is None:
                continue
            ssum = engine.summarize_sample(sess.id)
            session_statuses.append(sess.status.value)
            if sess.reviewer:
                reviewer_names.append(sess.reviewer)
            for att in engine.list_attempts(sess.id):
                if att.selection_status == AttemptSelectionStatus.SELECTED and att.calibration_reference:
                    cid = str(
                        att.calibration_reference.get("calibration_id")
                        or att.calibration_reference.get("calibration_profile_id")
                        or "Cal"
                    )
                    scale = att.calibration_reference.get("scale_x_um_per_pixel", "—")
                    cal_refs_seen[cid] = f"{cid} (Scale X={scale} um/px)"

            samp_rows.append(
                [
                    str(samp.sample_number),
                    samp.serial_number,
                    sess.status.value,
                    f"{ssum.completed_characteristics}/{ssum.required_characteristics}",
                    str(ssum.passed_characteristics),
                    str(ssum.failed_characteristics),
                    str(ssum.pending_characteristics),
                    ssum.overall_result.value,
                ]
            )

        t_samp = Table(
            samp_rows,
            colWidths=[16 * mm, 36 * mm, 28 * mm, 20 * mm, 16 * mm, 16 * mm, 18 * mm, 32 * mm],
            repeatRows=1,
        )
        t_samp.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.8),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ]
            )
        )
        story.append(t_samp)
        story.append(Spacer(1, 3 * mm))

        # 4. Characteristic Measurement Results & Attempts
        story.append(Paragraph("3. Characteristic Measurement Results & Selected Attempts", sec_style))
        res_headers = [
            "Sample",
            "Characteristic",
            "Nominal",
            "Limits",
            "Actual",
            "Deviation",
            "Unit",
            "Attempts",
            "Result",
        ]
        res_rows: list[list[str]] = [res_headers]
        for samp in samples:
            sess = engine.get_session_for_sample(samp.id)
            if sess is None:
                continue
            evals = {e.characteristic_id: e for e in engine.list_evaluations(sess.id)}
            for ch in ver.characteristics:
                ev = evals.get(ch.id)
                atts = engine.list_attempts(sess.id, ch.id)
                u_clean = ch.unit.value.replace("µm", "um")
                nom_s = f"{ch.nominal_value:.{decimals}f}"
                lim_s = f"[{ch.lower_limit:.{decimals}f}, {ch.upper_limit:.{decimals}f}]"
                act_s = (
                    f"{ev.actual_value_snapshot:.{decimals}f}"
                    if (ev and ev.actual_value_snapshot is not None)
                    else "—"
                )
                dev_s = (
                    f"{ev.deviation_snapshot:+.{decimals}f}"
                    if (ev and ev.deviation_snapshot is not None)
                    else "—"
                )
                res_s = ev.result.value if ev is not None else EvaluationResult.PENDING.value
                res_rows.append(
                    [
                        f"S{samp.sample_number}",
                        f"{ch.characteristic_code}: {ch.characteristic_name[:22]}",
                        nom_s,
                        lim_s,
                        act_s,
                        dev_s,
                        u_clean,
                        str(len(atts)),
                        res_s,
                    ]
                )

        t_res = Table(
            res_rows,
            colWidths=[13 * mm, 42 * mm, 18 * mm, 32 * mm, 18 * mm, 18 * mm, 11 * mm, 14 * mm, 16 * mm],
            repeatRows=1,
        )
        t_res.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0284C7")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("ALIGN", (2, 1), (8, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ]
            )
        )
        story.append(t_res)
        story.append(Spacer(1, 3 * mm))

        # 5. Calibration Traceability & Conclusion
        story.append(Paragraph("4. Calibration Traceability & Inspection Conclusion", sec_style))
        cal_text = ", ".join(cal_refs_seen.values()) if cal_refs_seen else "No valid physical calibration recorded."
        state_desc = (
            "APPROVED"
            if all(s == InspectionSessionStatus.APPROVED.value for s in session_statuses) and session_statuses
            else (
                "REJECTED"
                if any(s == InspectionSessionStatus.REJECTED.value for s in session_statuses)
                else (
                    "COMPLETED"
                    if all(
                        s in (InspectionSessionStatus.COMPLETED.value, InspectionSessionStatus.APPROVED.value)
                        for s in session_statuses
                    )
                    and session_statuses
                    else "INCOMPLETE / IN PROGRESS"
                )
            )
        )
        story.append(Paragraph(f"<b>Calibration References:</b> {cal_text}", body_style))
        story.append(
            Paragraph(
                f"<b>Workflow State:</b> {state_desc} | <b>Overall Batch Outcome:</b> {batch_summary.overall_result.value}",
                body_style,
            )
        )
        story.append(Spacer(1, 5 * mm))

        # 6. Inspector & Reviewer Approval / Signature Block
        reviewer_str = ", ".join(sorted(set(reviewer_names))) if reviewer_names else "Pending Review"
        sig_rows = [
            ["Inspector:", batch.created_by, "Signature:", "____________________", "Date:", "____________"],
            ["Reviewer:", reviewer_str, "Signature:", "____________________", "Date:", "____________"],
        ]
        t_sig = Table(sig_rows, colWidths=[22 * mm, 42 * mm, 20 * mm, 44 * mm, 14 * mm, 40 * mm])
        t_sig.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                    ("FONTNAME", (4, 0), (4, -1), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.0),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(t_sig)

        doc.build(story)
        return dest
