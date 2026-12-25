import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from gi.repository import Gtk, Adw, GLib, Gio, Gdk


def _find_metainfo_path():
    app_id = "io.github.tanaybhomia.DeepDive"
    paths = [
        os.path.join(sys.prefix, "share", "metainfo", f"{app_id}.metainfo.xml"),
        f"/app/share/metainfo/{app_id}.metainfo.xml",
        os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "data",
            f"{app_id}.metainfo.xml",
        ),
    ]
    for path in paths:
        if os.path.exists(path):
            return path
    return None


def _parse_version_tuple(version_str):
    parts = []
    for part in str(version_str).lstrip("v").split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def get_release_notes_data(last_seen_version=None):
    path = _find_metainfo_path()
    if not path:
        return "1.0.0", "", [], [], "<ul><li>No release notes available</li></ul>"

    try:
        tree = ET.parse(path)
        root = tree.getroot()
        releases_el = root.find("releases")
        if releases_el is None:
            return "1.0.0", "", [], [], "<ul><li>No release notes available</li></ul>"

        all_releases = []
        about_html_parts = []

        for rel in releases_el.findall("release"):
            version = rel.get("version", "1.0.0")
            date_str = rel.get("date", "")
            desc = rel.find("description")

            features = []
            bug_fixes = []
            current_bucket = features
            rel_html_parts = []

            if desc is not None:
                for child in desc:
                    if child.tag == "p" and child.text:
                        heading = child.text.strip()
                        if "fix" in heading.lower():
                            current_bucket = bug_fixes
                        else:
                            current_bucket = features
                        rel_html_parts.append(
                            f"<p>v{GLib.markup_escape_text(version)}: {GLib.markup_escape_text(heading)}</p>"
                        )
                    elif child.tag == "ul":
                        li_html = []
                        for li in child.findall("li"):
                            item_text = (li.text or "").strip()
                            if item_text:
                                current_bucket.append(item_text)
                                li_html.append(f"<li>{GLib.markup_escape_text(item_text)}</li>")
                        if li_html:
                            rel_html_parts.append("<ul>" + "".join(li_html) + "</ul>")

            if rel_html_parts:
                about_html_parts.extend(rel_html_parts)

            all_releases.append(
                {
                    "version": version,
                    "date": date_str,
                    "features": features,
                    "bug_fixes": bug_fixes,
                }
            )

        about_notes_html = (
            "".join(about_html_parts)
            if about_html_parts
            else "<ul><li>No release notes available</li></ul>"
        )

        if not all_releases:
            return "1.0.0", "", [], [], about_notes_html

        latest_version = all_releases[0]["version"]
        latest_date = all_releases[0]["date"]

        if last_seen_version:
            last_tuple = _parse_version_tuple(last_seen_version)
            unseen = [
                r for r in all_releases if _parse_version_tuple(r["version"]) > last_tuple
            ]
            releases_to_show = unseen if unseen else [all_releases[0]]
        else:
            releases_to_show = [all_releases[0]]

        shown_versions = {r["version"] for r in releases_to_show}
        previous_releases = [r for r in all_releases if r["version"] not in shown_versions]

        return latest_version, latest_date, releases_to_show, previous_releases, about_notes_html
    except Exception as e:
        print(f"XML parse error: {e}")
        return "1.0.0", "", [], [], "<ul><li>No release notes available</li></ul>"


def _open_uri(parent, uri):
    if hasattr(Gtk, "UriLauncher"):
        launcher = Gtk.UriLauncher.new(uri)
        launcher.launch(parent, None, None)
    else:
        Gio.AppInfo.launch_default_for_uri(uri, None)


class WhatsNewWindow(Adw.Window):
    def __init__(self, parent_win, version, date_str, releases_list, previous_releases=None):
        super().__init__(
            transient_for=parent_win,
            modal=True,
            default_width=520,
            default_height=680,
            resizable=True,
            title="",
        )
        self.set_size_request(380, 480)

        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        header_bar = Adw.HeaderBar(show_end_title_buttons=True)
        header_bar.add_css_class("flat")
        main_box.append(header_bar)

        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4,
            margin_top=0,
            margin_bottom=12,
        )

        rels_to_show = releases_list if releases_list else []
        is_multi_release = len(rels_to_show) > 1

        if not is_multi_release:
            title_text = (
                f"<span size='18000' weight='ultrabold'>What's New in v{GLib.markup_escape_text(version)}?</span>"
            )
        else:
            title_text = (
                "<span size='18000' weight='ultrabold'>What's New in Deep Dive?</span>"
            )

        title_lbl = Gtk.Label(
            label=title_text,
            use_markup=True,
            justify=Gtk.Justification.CENTER,
        )

        formatted_date = self._format_date(date_str)
        if not is_multi_release:
            subtitle_text = f"Released {formatted_date}" if formatted_date else ""
        else:
            subtitle_text = "Updates since your last visit"

        subtitle_lbl = Gtk.Label(
            label=f"<span size='small' foreground='gray'>{GLib.markup_escape_text(subtitle_text)}</span>"
            if subtitle_text
            else "",
            use_markup=True,
            justify=Gtk.Justification.CENTER,
        )

        title_box.append(title_lbl)
        if subtitle_text:
            title_box.append(subtitle_lbl)
        main_box.append(title_box)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)

        content_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=0,
            margin_start=24,
            margin_end=24,
            margin_bottom=24,
        )

        for r_idx, rel in enumerate(rels_to_show):
            self._append_release_section(
                content_box,
                rel,
                show_header=is_multi_release,
                is_first=(r_idx == 0),
            )
            if is_multi_release and r_idx < len(rels_to_show) - 1:
                sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
                sep.set_margin_top(12)
                sep.set_margin_bottom(12)
                content_box.append(sep)

        prev_list = previous_releases if previous_releases else []
        if prev_list:
            expander = Gtk.Expander(label="Previous Releases")
            expander.set_margin_top(8)
            expander.set_margin_bottom(8)
            prev_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, margin_top=8)
            for p_idx, rel in enumerate(prev_list):
                self._append_release_section(
                    prev_box,
                    rel,
                    show_header=True,
                    is_first=(p_idx == 0),
                )
                if p_idx < len(prev_list) - 1:
                    sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
                    sep.set_margin_top(12)
                    sep.set_margin_bottom(12)
                    prev_box.append(sep)
            expander.set_child(prev_box)
            content_box.append(expander)

        thanks_lbl = Gtk.Label(
            label="<span size='small' foreground='gray'>Thanks for reading, and stay focused!</span>",
            use_markup=True,
            justify=Gtk.Justification.CENTER,
            margin_top=14,
            margin_bottom=10,
        )
        content_box.append(thanks_lbl)

        full_changelog_btn = Gtk.Button(label="Full Release Notes ↗")
        full_changelog_btn.add_css_class("pill")
        full_changelog_btn.set_halign(Gtk.Align.CENTER)
        full_changelog_btn.set_margin_top(2)
        full_changelog_btn.set_margin_bottom(16)
        full_changelog_btn.connect(
            "clicked",
            lambda btn: _open_uri(
                self, "https://github.com/tanaybhomia/DeepDive/releases"
            ),
        )
        content_box.append(full_changelog_btn)

        support_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        support_card.add_css_class("deepdive-support-card")
        support_card.set_margin_top(4)

        support_title = Gtk.Label(
            label="This release was made possible by users like you!",
            wrap=True,
            justify=Gtk.Justification.CENTER,
            halign=Gtk.Align.CENTER,
        )
        support_title.add_css_class("support-title")

        support_msg = Gtk.Label(
            label="I love making Deep Dive, but I cannot do it alone. Help support further development by donating.",
            wrap=True,
            justify=Gtk.Justification.CENTER,
            halign=Gtk.Align.CENTER,
        )
        support_msg.add_css_class("support-text")

        donate_btn = Gtk.Button(label="❤ Support Deep Dive")
        donate_btn.add_css_class("deepdive-support-btn")
        donate_btn.set_halign(Gtk.Align.CENTER)
        donate_btn.connect(
            "clicked",
            lambda btn: _open_uri(
                self, "https://tanaybhomia.github.io/DeepDive/donate.html"
            ),
        )

        support_card.append(support_title)
        support_card.append(support_msg)
        support_card.append(donate_btn)
        content_box.append(support_card)

        clamp = Adw.Clamp(maximum_size=520, tightening_threshold=420)
        clamp.set_child(content_box)
        scroll.set_child(clamp)
        main_box.append(scroll)
        self.set_content(main_box)

    def _append_release_section(self, container, rel, show_header=True, is_first=True):
        rel_ver = rel.get("version", "")
        rel_date = rel.get("date", "")

        if show_header:
            rel_formatted_date = self._format_date(rel_date)
            date_part = (
                f" <span size='small' foreground='gray'>({GLib.markup_escape_text(rel_formatted_date)})</span>"
                if rel_formatted_date
                else ""
            )
            ver_header_lbl = Gtk.Label(
                label=f"<span size='13500' weight='bold'>Version {GLib.markup_escape_text(rel_ver)}</span>{date_part}",
                use_markup=True,
                halign=Gtk.Align.START,
                margin_top=4 if is_first else 14,
                margin_bottom=6,
            )
            container.append(ver_header_lbl)

        features = rel.get("features", [])
        bug_fixes = rel.get("bug_fixes", [])

        if features:
            feat_title = Gtk.Label(
                label="<b>New Features</b>",
                use_markup=True,
                halign=Gtk.Align.START,
                margin_top=8,
                margin_bottom=8,
            )
            container.append(feat_title)

            feat_box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=10,
                margin_bottom=14,
            )
            for item in features:
                feat_box.append(self._build_bullet_row(item))
            container.append(feat_box)

        if bug_fixes:
            fix_title = Gtk.Label(
                label="<b>Bug Fixes</b>",
                use_markup=True,
                halign=Gtk.Align.START,
                margin_top=12 if features else 8,
                margin_bottom=8,
            )
            container.append(fix_title)

            fix_box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=10,
                margin_bottom=14,
            )
            for item in bug_fixes:
                fix_box.append(self._build_bullet_row(item))
            container.append(fix_box)

    def _format_date(self, date_str):
        if not date_str:
            return ""
        try:
            d_obj = datetime.strptime(date_str, "%Y-%m-%d")
            return d_obj.strftime("%B %d, %Y").replace(" 0", " ")
        except Exception:
            return date_str

    def _build_bullet_row(self, item):
        if ":" in item:
            title_part, _sep, body_part = item.partition(":")
            b_title = GLib.markup_escape_text(title_part.strip())
            b_body = GLib.markup_escape_text(body_part)
            item_markup = f"<b>{b_title}:</b>{b_body}"
        else:
            item_markup = GLib.markup_escape_text(item)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bullet = Gtk.Label(label="•", valign=Gtk.Align.START)
        bullet.add_css_class("dim-label")
        item_lbl = Gtk.Label(
            label=item_markup,
            use_markup=True,
            wrap=True,
            xalign=0,
            hexpand=True,
            justify=Gtk.Justification.LEFT,
            halign=Gtk.Align.FILL,
        )
        row.append(bullet)
        row.append(item_lbl)
        return row

    def _on_key_pressed(self, controller, keyval, keycode, state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False
