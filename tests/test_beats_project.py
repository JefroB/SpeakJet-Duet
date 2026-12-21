import pytest

from speakjet_duet.models.project import Project, VoiceId, create_starter_project, save_project_atomic, load_project
from speakjet_duet.ui.undo import ProjectUndoStack

A, B = VoiceId.A, VoiceId.B


def test_legacy_roles_and_pattern_roundtrip(tmp_path):
    from speakjet_duet.models.project import ControllerEvent
    duet = create_starter_project()
    duet.voice_b.notes[0].tone = "stress"
    duet.voice_a.notes[0].consonant_speed = "slow"
    duet.voice_a.controllers.append(ControllerEvent("volume", A, 12, "cc", 7, 93))
    song = duet.to_dict()
    legacy = {key: song[key] for key in ('voice_a', 'voice_b', 'name')}
    legacy['schema_version'] = 1
    for key in ('voice_a', 'voice_b'):
        legacy[key].pop('role', None)
    p = Project.from_dict(legacy)
    assert p.voice_a.role == p.voice_b.role == 'sing'
    a = p.voice_a.to_dict()
    before = p.voice_b.to_dict()
    for first, second in (('beatbox','sing'),('beatbox','beatbox'),('sing','beatbox'),('sing','sing')):
        p.set_role(A, first)
        p.set_role(B, second)
        restored = Project.from_dict(p.to_dict())
        assert restored.voice_a.to_dict() == dict(a, role=first)
        assert restored.voice_b.to_dict() == dict(before, role=second)
    p.set_role(B, 'beatbox')
    assert len(p.active_pattern.rows) == 18
    p.active_pattern.toggle(p.active_pattern.rows[0], 0)
    p.beat_speeds[B] = 0
    p.effect_names[203] = 'Laser'
    p.new_pattern(duplicate=True)
    path = tmp_path / 'test.sjduet'
    save_project_atomic(p, path)
    q = load_project(path)
    assert q.to_dict() == p.to_dict()
    assert q.schema_version == 2
    assert q.active_pattern.rows[0].hits == {0}
    assert q.effect_names[203] == 'Laser'
    q.set_role(B, 'sing')
    assert q.voice_b.to_dict() == before
    q.set_role(B, 'beatbox')
    assert len(q.active_pattern.rows) == 18


def test_step_ownership_and_undo():
    p = Project()
    pat = p.active_pattern
    a, b, c = [pat.add_row(vid, 'K') for vid in (A, B, B)]
    pat.resize(32)
    for row in (a,b):
        pat.toggle(row, 28)
    stack = ProjectUndoStack()
    stack.push('move', p)
    pat.toggle(c, 28)
    assert a.hits == c.hits == {28} and not b.hits
    with pytest.raises(ValueError):
        pat.reassign(c, A)
    assert c.chip == B
    original = stack.undo(p)
    assert original.active_pattern.rows[1].hits == {28}
    assert stack.redo(original).active_pattern.rows[2].hits == {28}
    p.new_pattern(duplicate=True)
    assert p.active_pattern.rows[0].id != a.id
    p.active_pattern.resize(16)
    assert not p.active_pattern.rows[0].hits and a.hits == {28}
    pat.toggle(a, 28)
    assert not a.hits
    pat.reassign(c, A)
    pat.remove_row(b)
    assert c.chip == A and b not in pat.rows


@pytest.mark.parametrize('bad', ['role', 'active', 'duplicate', 'range'])
def test_bad_beat_data_rejected(bad):
    p = Project()
    p.set_role(A, 'beatbox')
    raw = p.to_dict()
    rows = raw['patterns'][0]['rows']
    if bad == 'role':
        raw['voice_a']['role'] = 'both'
    elif bad == 'active':
        raw['active_pattern_id'] = 'missing'
    elif bad == 'duplicate':
        rows[0]['hits'] = rows[1]['hits'] = [0]
    else:
        rows[0]['hits'] = [16]
    with pytest.raises(ValueError):
        Project.from_dict(raw)
