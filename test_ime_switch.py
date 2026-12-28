"""Switch decisions without a display or a real session bus.
See test_native/guest/check_pinyin.py for the private Xorg and real Fcitx round trip."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

path = Path(__file__).resolve().parent / 'src/Claude-HostFiles/view/native_ime.py'
spec = importlib.util.spec_from_file_location('input_switch', path)
ime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ime)


class HandOff(unittest.TestCase):
    def exercise(self, states):
        sequence = iter(states)
        calls = []
        def control(op):
            calls.append(op)
            if op == 'State':
                return next(sequence, None)
        clock = Mock()
        clock.monotonic.side_effect = [i / 4 for i in range(10)]
        with patch.object(ime, 'time', clock):
            return ime.activate_fcitx(control, 1.25), calls

    def test_running_without_context_does_not_mean_active(self):
        self.assertEqual(self.exercise([0] * 4), (b'N', ['State'] * 4))

    def test_delayed_focus_activates_once_after_focus(self):
        result, steps = self.exercise([None, 0, 1, 2])
        self.assertEqual(result, b'F')
        self.assertEqual(steps, ['State', 'State', 'State', 'Activate', 'State'])

    def test_already_active_does_not_toggle_language(self):
        self.assertEqual(self.exercise([2]), (b'F', ['State']))

    def test_unconfirmed_activation_is_not_a_success(self):
        result, steps = self.exercise([1, 1, None, 1])
        self.assertEqual((result, steps.count('Activate')), (b'N', 1))

    def test_disconnection_restores_daemon_only(self):
        service, actions = Mock(active=True), Mock()
        switch = ime.Switch(service, actions.stop, actions.start, actions.verify)
        self.assertEqual(switch.linux(), b'Y')
        service.release.assert_called_once_with()
        self.assertEqual(actions.mock_calls, [call.start()])

    def test_focus_listener_expires_if_the_connection_ends_in_linux_mode(self):
        service, actions = Mock(active=True), Mock()
        actions.verify.return_value = b'F'
        switch = ime.Switch(service, actions.stop, actions.start, actions.verify)
        self.assertEqual(switch.linux(True), b'F')
        service.release.assert_called_once_with(keep_position=True)
        service.active = False
        self.assertEqual(switch.linux(), b'Y')
        service.close_position.assert_called_once_with()
        self.assertEqual(actions.mock_calls, [call.start(), call.verify()])

    def test_failed_acquisition_recovers_both_on_error_and_refusal(self):
        for fail in (False, True):
            service, actions = Mock(active=False), Mock()
            switch = ime.Switch(service, actions.stop, actions.start, actions.verify)
            if fail:
                service.own.side_effect = OSError
                with self.assertRaises(OSError):
                    switch.windows()
            else:
                service.own.return_value = False
                self.assertEqual(switch.windows(), b'N')
            self.assertEqual(actions.mock_calls, [call.stop(), call.start()])

    def test_selected_input_must_confirm_even_if_helper_was_already_idle(self):
        service, actions = Mock(active=False), Mock()
        actions.verify.return_value = b'N'
        switch = ime.Switch(service, actions.stop, actions.start, actions.verify)
        self.assertEqual(switch.linux(True), b'N')
        service.release.assert_not_called()
        self.assertEqual(actions.mock_calls, [call.start(), call.verify()])


class Position(unittest.TestCase):
    """The optional reader cannot authorize a target, insert text or read the text."""
    def setUp(self):
        self.gio, self.glib = Mock(), Mock()
        self.glib.Error = OSError
        self.glib.Variant.side_effect = lambda signature, args: args
        self.reader = ime.DesktopCaret(Mock(), self.gio, self.glib)
        self.reader.link = Mock()
        self.owner = ':1.9'
        self.target = (':1.7', '/field')
        self.reader.cancel.is_cancelled.return_value = False
        self.reader.bus.call_sync.return_value.unpack.return_value = (31,)
        self.pid, self.state, self.role, self.offset = 31, (1 << 7) | (1 << 12), 61, 2
        self.calls = []
        self.count, self.link_index, self.box = 0, -1, (345, 295, 418, 22)
        self.rects = {1: (38, 72, 13, 17), 2: (51, 72, 0, 17)}

        def reply(_, path, iface, method, args, signature, flags, timeout, token):
            self.assertIn(timeout, range(1, 46))
            self.calls.append(method)
            if method == 'Get' and args == ('org.a11y.atspi.Accessible', 'Parent'):
                self.calls[-1] = 'Parent'
                data = (self.parent,)
            elif self.role == 73 and method in ('GetRole', 'GetState') and path != self.target[1]:
                self.assertEqual(path, self.parent[1])
                data = {'GetRole': (self.outer_role,), 'GetState': ([self.outer_state, 0],)}[method]
            elif method == 'GetMatches':
                self.assertEqual(iface, 'org.a11y.atspi.Collection')
                self.assertEqual(args[0][0], [(1 << 7) | (1 << 12), 0])
                self.assertEqual(args[1:], (1, 2, True))
                data = (self.matches,)
            elif method == 'GetCharacterExtents':
                self.assertEqual(args[1], 0)
                data = self.rects[args[0]]
            elif method == 'Get':
                self.assertEqual(args[0], 'org.a11y.atspi.Text')
                data = ({'CaretOffset': self.offset, 'CharacterCount': self.count}[args[1]],)
            elif method == 'GetLinkIndex':
                self.assertEqual((iface, args), ('org.a11y.atspi.Hypertext', (0,)))
                data = (self.link_index,)
            elif method == 'GetExtents':
                self.assertEqual((iface, args), ('org.a11y.atspi.Component', (0,)))
                data = (self.box,)
            else:
                data = {'GetConnectionUnixProcessID': (self.pid,), 'GetRole': (self.role,),
                        'GetState': ([self.state, 0],)}[method]
            return Mock(unpack=lambda: data)

        self.reader.link.call_sync.side_effect = reply

    def read(self):
        return self.reader.read(self.owner, self.target)

    def test_reconnect_only_remembers_standard_ids_for_one_bus(self):
        r = self.reader
        r.link.is_closed.return_value = False
        r.link.get_guid.return_value = 'one'
        ident = (':1.42', '/org/a11y/atspi/accessible/138')
        for r.target in (None, ('peer', ident[1]), (':1.42a', ident[1])):
            self.assertIsNone(r.hint())
        r.target = ident
        hint = r.hint()
        self.assertEqual(hint, ('one', ident[0]))
        for guid in ('two', 'one'):
            link = Mock()
            link.get_guid.return_value = guid
            self.gio.DBusConnection.new_for_address_finish.return_value = link
            r.target, r.resume = None, hint
            r.connected(None, Mock())
            self.assertIsNone(r.resume)
            self.assertEqual(r.target, (ident[0], None) if guid == 'one' else None)
            link.call_sync.assert_not_called()

    def test_reconnect_resolves_one_focused_editable_on_the_same_peer_once(self):
        peer = self.target[0]
        self.target = (peer, None)
        self.matches = [(peer, '/org/a11y/atspi/accessible/142')]
        self.assertEqual(self.read(), (51, 72, 1, 17))
        self.assertEqual(self.read(), (51, 72, 1, 17))
        self.assertEqual(self.calls.count('GetMatches'), 1)
        self.assertEqual(self.calls.count('GetState'), 2)
        self.state = 1 << 7
        self.assertIsNone(self.read())

    def test_no_unverified_or_ambiguous_reconnect(self):
        self.target = (self.target[0], None)
        self.pid = 32
        self.assertIsNone(self.read())
        self.assertNotIn('GetMatches', self.calls)
        self.pid = 31
        one = (self.target[0], '/org/a11y/atspi/accessible/5')
        for self.matches in ([], [one, one], [(':1.3', one[1])], [(one[0], '/invalid')]):
            self.reader.rejoined = None
            self.assertIsNone(self.read())
        self.assertNotIn('Get', self.calls)
        self.assertNotIn('GetState', self.calls)

    def test_no_geometry_hint_for_password_or_when_focus_is_gone(self):
        for protected, focused in [(True, True), (False, False), (False, True)]:
            s = object.__new__(ime.Service)
            s.session = s.bus = Mock()
            s.position, s.visit, s.landing = Mock(), 1, None
            s.focus = '/box' if focused else None
            s.contexts = {'/box': dict(sender=':1.2', cap=ime.HIDDEN_BOX if protected else 0, rect=(2,3,1,8))}
            s.bound = (b'1234','/box',1)
            listener = s.position
            s.release()
            self.assertIsNone(s.bound)
            self.assertIsNone(s.position)
            listener.close.assert_called_once_with()
            if protected or not focused:
                listener.hint.assert_not_called()
                self.assertIsNone(s.resume)
            else:
                listener.hint.assert_called_once_with()

    def test_local_addresses_only(self):
        for address in ['tcp:host=invalid', 'unix:path=/a;tcp:host=invalid', 'autolaunch:']:
            self.reader.bus.call_finish.return_value.unpack.return_value = (address,)
            self.reader.address(self.reader.bus, None)
        self.gio.DBusConnection.new_for_address.assert_not_called()

    def test_same_process_required(self):
        self.pid = 33
        self.assertIsNone(self.read())
        self.assertEqual(self.calls, ['GetConnectionUnixProcessID'])

    def test_focused_editable_required(self):
        for self.state in (0, 1 << 7, 1 << 12):
            self.assertIsNone(self.read())
        self.assertNotIn('Get', self.calls)

    def test_no_offset_query_in_password_or_unknown_role(self):
        for self.role in (40, 0, 900):
            self.assertEqual(self.read(), b'S' if self.role == 40 else None)
        self.assertNotIn('Get', self.calls)
        self.assertNotIn('GetCharacterExtents', self.calls)

    def editor(self):
        s = object.__new__(ime.Service)
        self.reader.target = self.target
        s.session = s.bus = Mock()
        s.position, s.visit, s.landing = self.reader, 1, None
        s.focus, s.bound = '/one', None
        s.contexts = {'/one': dict(sender=self.owner, cap=0, rect=(7, 8, 1, 19))}
        s.landed = s.settled = Mock()
        return s, ime.actions(s, None, lambda fn, **kw: fn())

    def test_sensitive_capability_never_needs_accessibility(self):
        for flag in (8, 1 << 36):
            s, act = self.editor()
            s.contexts[s.focus]['cap'] = flag
            self.assertEqual(act(b'C', b''), (b'S', (0, 0, 0, 0)))
            self.assertEqual(act(b'B', b'1234')[0], b'S')
            self.assertEqual(act(b'T', b'1234x')[0], b'S')
            self.assertEqual(self.calls, [])
            s.bus.emit_signal.assert_not_called()

    def test_first_composition_checks_role_before_any_poll(self):
        s, act = self.editor()
        self.role = 40
        self.assertEqual(act(b'B', b'1234')[0], b'S')
        self.assertIsNone(s.bound)
        self.assertEqual(act(b'C', b''), (b'S', (0, 0, 0, 0)))
        self.assertIsNone(s.location())
        self.assertNotIn('Get', self.calls)
        self.assertIn('GetRole', self.calls)
        s.bus.emit_signal.assert_not_called()
        self.role = 79
        self.reader.target = (self.target[0], '/public')
        self.assertEqual(act(b'B', b'1235')[0], b'Y')
        self.assertNotIn('Get', self.calls)

    def test_private_before_commit_cancels_the_composition(self):
        s, act = self.editor()
        self.assertEqual(act(b'B', b'1234')[0], b'Y')
        self.role = 40
        self.assertEqual(act(b'T', b'1234x'), (b'S', (0, 0, 0, 0)))
        self.assertIsNone(s.bound)
        self.role = 79
        self.reader.target = (self.target[0], '/other')
        self.assertEqual(act(b'T', b'1234x')[0], b'M')
        s.bus.emit_signal.assert_not_called()
        self.assertNotIn('Get', self.calls)

    def test_role_proof_ignores_new_rect_but_not_new_focus(self):
        s, act = self.editor()
        ticket = s.location()
        s.contexts[s.focus]['rect'] = (21, 2, 1, 19)
        self.assertEqual(s.refresh(ticket, b'S')[0], b'S')
        self.reader.target = (self.target[0], '/other')
        self.assertEqual(s.refresh(ticket, b'S')[0], b'Y')
        self.assertFalse(s.check(ticket, None))
        self.assertEqual(act(b'B', b'1234')[0], b'Y')

    def test_caret_and_end_of_line(self):
        self.assertEqual(self.read(), (51, 72, 1, 17))
        self.rects[2] = (0, 0, 0, 0)
        self.role = 79
        self.assertEqual(self.read(), (51, 72, 1, 17))

    def empty(self):
        self.role, self.offset = 79, 0
        self.rects = {0: (0, 0, 0, 0), 1: (0, 0, 0, 0)}

    def test_empty_entry_can_be_located_before_the_first_key(self):
        self.empty()
        self.assertEqual(self.read(), (345, 295, 1, 20))
        self.box = (17, 3, 85, 16)
        self.assertEqual(self.read(), (17, 3, 1, 16))

    def test_empty_editor_moved_from_body_to_bottom_before_first_word(self):
        self.empty()
        self.box = (516, 740, 660, 22)
        self.rects[0] = (540, 422, 1, 19)
        self.assertEqual(self.read(), (516, 740, 1, 20))
        self.rects[0] = (519, 742, 1, 19)
        self.assertEqual(self.read(), (519, 742, 1, 19))
        self.box = (516, 410, 660, 22)
        self.assertEqual(self.read(), (519, 412, 1, 19))

    def test_empty_editor_ignores_a_placeholder_on_another_line(self):
        self.empty()
        self.offset = self.count = 1
        self.link_index = 0
        self.rects[0] = (540, 422, 74, 19)
        self.box = (516, 740, 660, 22)
        self.assertEqual(self.read(), (516, 740, 1, 20))
        self.rects[1] = (614, 422, 1, 19)
        self.assertEqual(self.read(), (516, 740, 1, 20))

    def test_real_text_is_not_repositioned_as_an_empty_editor(self):
        self.empty()
        self.count = 32
        self.rects[0] = (540, 422, 1, 19)
        self.box = (516, 740, 660, 22)
        self.assertEqual(self.read(), (540, 422, 1, 19))

    def test_only_the_position_reply_moves_to_the_new_empty_input(self):
        self.empty()
        s, act = self.editor()
        self.rects[0] = (540, 422, 1, 19)
        self.box = (516, 740, 660, 22)
        self.assertEqual(act(b'C', b''), (b'Y', (516, 740, 1, 20)))
        self.assertIsNone(s.bound)
        s.bus.emit_signal.assert_not_called()

    def test_single_embedded_placeholder_has_no_character_advance(self):
        self.empty()
        self.offset = self.count = 1
        self.link_index = 0
        self.rects[0] = (40, 30, 0, 0)
        self.assertEqual(self.read(), (345, 295, 1, 20))

    def test_first_word_starts_before_painted_placeholder(self):
        self.empty()
        self.offset = self.count = 1
        self.link_index = 0
        self.box = (516, 740, 660, 22)
        self.rects[0] = (519, 742, 145, 19)
        self.rects[1] = (664, 742, 1, 19)
        self.assertEqual(self.read(), (519, 742, 1, 19))

    def test_empty_field_rejects_stale_column_after_reflow(self):
        self.empty()
        self.box = (516, 740, 660, 22)
        for x in (312, 1230):
            self.rects[0] = (x, 742, 1, 19)
            self.assertEqual(self.read(), (516, 740, 1, 20))

    def test_placeholder_with_width_cannot_move_the_first_word(self):
        self.empty()
        self.offset = self.count = 1
        self.link_index = 0
        self.rects[0] = (313, 299, 78, 19)
        self.assertEqual(self.read(), (313, 299, 1, 19))

    def test_cleared_field_keeps_only_its_own_measured_insets(self):
        self.empty()
        self.box = (329, 281, 418, 30)
        self.rects[0] = (337, 286, 78, 19)
        self.assertEqual(self.read(), (337, 286, 1, 19))
        self.rects[0] = (0, 0, 0, 0)
        self.box = (100, 80, 418, 30)
        self.assertEqual(self.read(), (108, 85, 1, 19))
        self.box = (100, 80, 240, 30)
        self.assertEqual(self.read(), (100, 80, 1, 20))
        self.box = (100, 80, 418, 30)
        self.target = (self.target[0], '/another')
        self.assertEqual(self.read(), (100, 80, 1, 20))

    def paragraph(self):
        self.outer_state, self.outer_role = self.state, 79
        self.state, self.role = 1 << 7, 73
        self.parent = (self.target[0], '/org/a11y/atspi/accessible/412')
        self.rects = {1: (361, 296, 16, 19), 2: (0, 0, 0, 0)}

    def test_next_word_uses_actual_last_glyph_in_the_focused_entry(self):
        self.paragraph()
        self.assertEqual(self.read(), (377, 296, 1, 19))
        self.assertEqual(self.calls.count('Parent'), 1)

    def test_paragraph_requires_its_own_focused_editable_parent(self):
        self.paragraph()
        valid = self.parent
        for self.parent in ((':1.4', valid[1]), (valid[0], '/other'), (), self.target):
            self.assertIsNone(self.read())
        self.parent = valid
        for self.outer_state in (1 << 7, 1 << 12, 0):
            self.assertIsNone(self.read())
        self.outer_state = 1 << 7 | 1 << 12
        self.outer_role = 73
        self.assertIsNone(self.read())
        self.outer_role = 40
        self.assertEqual(self.read(), b'S')
        self.assertNotIn('Get', self.calls)
        self.assertNotIn('GetCharacterExtents', self.calls)

    def test_first_typed_character_is_not_a_placeholder(self):
        self.empty()
        self.offset = self.count = 1
        self.assertIsNone(self.read())
        self.rects[0] = (85, 30, 16, 19)
        self.assertEqual(self.read(), (101, 30, 1, 19))
        self.assertNotIn('GetExtents', self.calls)

    def test_empty_fallback_requires_a_confirmed_entry(self):
        self.empty()
        self.role = 61
        self.assertIsNone(self.read())
        self.role, self.count = 79, 2
        self.assertIsNone(self.read())
        self.count = True
        self.assertIsNone(self.read())
        self.assertNotIn('GetExtents', self.calls)

    def test_empty_bounds_are_validated(self):
        self.empty()
        for box in [(0, 0, 45, 22), (-1, 48, 90, 22), (45, 90, 0, 0),
                    (12, 30, 420, 999999), ('5', 7, 30, 14)]:
            self.box = box
            self.assertIsNone(self.read())

    def test_new_focus_or_later_geometry_cannot_be_overwritten(self):
        self.empty()
        s = Mock()
        ticket = ime.Location(self.reader, self.target, 7, self.owner, '/one', (0, 0, 0, 0))
        s.position, s.focus, s.contexts = self.reader, '/one', {'/one': {'rect': (5, 6, 1, 21)}}
        self.reader.target = self.target
        for changed in (ticket._replace(visit=8), ticket._replace(rect=(5, 6, 1, 21))):
            s.location.return_value = changed
            ime.Service.refresh(s, ticket, (345, 295, 1, 20))
            self.assertEqual(s.contexts['/one']['rect'], (5, 6, 1, 21))

    def test_invalid_geometry_is_not_an_anchor(self):
        for rect in [(0, 0, 1, 17), (-5, 40, 1, 15), (70, 30, 1, 900), ('a', 1, 1, 1)]:
            self.rects[2] = rect
            self.assertIsNone(self.read())

    def test_single_deadline_and_no_retry_on_timeout(self):
        with patch.object(ime.time, 'monotonic', side_effect=[10, 10.05]):
            self.assertIsNone(self.read())
        self.assertEqual(self.calls, [])

    def test_missing_bus_uses_existing_position(self):
        self.reader.link.call_sync.side_effect = OSError
        self.assertIsNone(self.read())
        self.reader.link = None
        self.assertIsNone(self.read())


if __name__ == '__main__':
    unittest.main()
