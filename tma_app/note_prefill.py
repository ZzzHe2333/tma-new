"""Nonblocking mass prefill; never overwrite a user's multiline edits."""
from PySide6.QtWidgets import QPlainTextEdit
from .mass_lookup import note_text_for_curve, format_note_text, imported_mass_mg
from .mass_jobs import MassLookupJob
from .path_settings import cached_mass_source, settings_revision


def quick_mass(owner, curve):
    """Use a confirmed sample weight or query the configured table off the GUI thread."""
    metadata = curve.dataset.metadata
    source = metadata.get('LookupMassConfigSource')
    if not metadata.get('LookupMassStatus') and (not source or source == [cached_mass_source()]):
        mass = imported_mass_mg(curve)
        if mass is not None:
            owner._place_quick_note(curve, mass)
            return

    sample = curve.sample_name
    document = owner.active_document()
    domain = owner.domain
    revision = settings_revision()
    job = owner._quick_note_job = MassLookupJob([(curve.uid, sample)], None, owner)
    matches = {}
    job.row_ready.connect(matches.__setitem__)

    def finished():
        if owner._quick_note_job is not job:
            return
        owner._quick_note_job = None
        job.deleteLater()
        if (owner._closing or not owner.member_active or owner.active_document() is not document
                or owner.domain != domain or owner.current_data_curve() is not curve
                or curve.sample_name != sample or curve not in owner.visible_curves()
                or curve.axis not in owner.axes):
            return
        from .mass_normalization import match_mass_mg
        match = matches.get(curve.uid)
        mass = None
        if (revision == settings_revision() and not job.error_message and match is not None
                and not match.unavailable and '源暂不可用' not in match.message):
            mass = match_mass_mg(match)
            if mass is not None:
                # A delayed import-time lookup must not overwrite the mass
                # just used for this note, even after opening the file twice.
                owner.invalidate_import_mass_targets({curve.dataset.document_key})
                owner.update_curve_mass(curve, match, source=job.resolved_source)
                owner.refresh_mass_display(curve.dataset)
        owner._place_quick_note(curve, mass)

    job.finished.connect(finished)
    job.start()


def prepare(dialog,curve):
    initial=note_text_for_curve(curve)
    dialog.setTextValue(initial)
    editor=dialog.findChild(QPlainTextEdit)
    dialog._note_edited=False;dialog._note_setting=False
    def edited():
        if not dialog._note_setting:dialog._note_edited=True
    if editor is not None:editor.textChanged.connect(edited)
    # Import already supplied a matched value. Opening an editor should reuse it.
    if curve.dataset.metadata.get('LookupMassSample')==[curve.sample_name] and curve.dataset.metadata.get('LookupMass'):
        if curve.dataset.metadata.get('LookupMassStatus'):
            dialog.setLabelText('文字（支持多行；m 来源暂不可用，已保留此前重量，请核对）')
        return None
    sample=curve.sample_name;revision=settings_revision()
    dialog.setLabelText('文字（支持多行；m 未就绪时先填 0.50 mg，可核对修改）')
    job=MassLookupJob([('note',sample)],None,dialog)
    def ready(key,match):
        if (dialog._note_edited or match.value is None or curve.sample_name!=sample
                or settings_revision()!=revision):return
        from .mass_normalization import match_mass_mg
        mass=match_mass_mg(match)
        if mass is not None:
            dialog._note_setting=True
            try:dialog.setTextValue(format_note_text(mass))
            finally:dialog._note_setting=False
    def finished():
        if settings_revision()!=revision:
            dialog.setLabelText('文字（m 数据源已变化，请核对称取质量）')
        elif job.error_message:
            dialog.setLabelText('文字（m 未读取，请核对称取质量）')
    job.row_ready.connect(ready);job.finished.connect(finished);job.start()
    return job
