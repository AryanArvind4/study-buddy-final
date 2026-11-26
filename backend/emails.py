"""StudyBuddy email templates, styled like the website (zinc neutrals, indigo accent).

Email clients only support a small subset of HTML/CSS, so these use tables and
inline styles. Every email also gets a plain-text version.
"""
import html

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,'Noto Sans TC',sans-serif"
MONO = "'SFMono-Regular',Menlo,Consolas,'Liberation Mono',monospace"


def _layout(*, site_url, preheader, heading, intro, body_html="", cta=None, footer_note):
    """Wrap content in the shared StudyBuddy email layout. Text arguments are escaped here."""
    esc = html.escape
    cta_html = ""
    if cta:
        label, link = cta
        cta_html = f"""
              <tr><td style="padding:8px 32px 4px;">
                <table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
                  <td bgcolor="#4f46e5" style="border-radius:8px;">
                    <a href="{esc(link)}" style="display:inline-block;padding:12px 22px;font-family:{FONT};font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;border-radius:8px;">{esc(label)} &rarr;</a>
                  </td>
                </tr></table>
              </td></tr>"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>{esc(heading)}</title>
</head>
<body style="margin:0;padding:0;background:#f4f4f5;">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent;">{esc(preheader)}</div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#f4f4f5" style="background:#f4f4f5;">
    <tr><td align="center" style="padding:32px 16px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px;">
        <tr><td style="background:#ffffff;border:1px solid #e4e4e7;border-radius:16px;overflow:hidden;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
            <tr><td height="4" bgcolor="#6366f1" style="height:4px;line-height:4px;font-size:0;background:#6366f1;background-image:linear-gradient(90deg,#6366f1,#8b5cf6,#0ea5e9);">&nbsp;</td></tr>
            <tr><td style="padding:28px 32px 0;">
              <table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
                <td style="vertical-align:middle;"><img src="{esc(site_url)}/email-logo.png" width="32" height="32" alt="" style="display:block;border:0;border-radius:8px;"></td>
                <td style="vertical-align:middle;padding-left:10px;font-family:{FONT};font-size:17px;font-weight:600;color:#09090b;letter-spacing:-0.2px;">StudyBuddy</td>
              </tr></table>
            </td></tr>
            <tr><td style="padding:28px 32px 0;font-family:{FONT};">
              <h1 style="margin:0 0 8px;font-size:22px;line-height:1.3;font-weight:600;color:#09090b;letter-spacing:-0.3px;">{esc(heading)}</h1>
              <p style="margin:0;font-size:15px;line-height:1.6;color:#52525b;">{esc(intro)}</p>
            </td></tr>
            {body_html}
            {cta_html}
            <tr><td style="padding:28px 32px 28px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
                <td style="border-top:1px solid #e4e4e7;padding-top:18px;font-family:{FONT};font-size:13px;line-height:1.6;color:#71717a;">{esc(footer_note)}</td>
              </tr></table>
            </td></tr>
          </table>
        </td></tr>
        <tr><td align="center" style="padding:18px 8px 0;font-family:{FONT};font-size:12px;line-height:1.6;color:#a1a1aa;">
          StudyBuddy &middot; Made for NTHU students and staff &middot;
          <a href="{esc(site_url)}" style="color:#a1a1aa;text-decoration:underline;">studybuddynthu.org</a>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


def code_email(code, site_url, minutes=10):
    """Verification code email. Returns (subject, html, text)."""
    code = html.escape(str(code))
    body = f"""
            <tr><td style="padding:24px 32px 8px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
                <td align="center" bgcolor="#eef2ff" style="background:#eef2ff;border:1px solid #c7d2fe;border-radius:12px;padding:22px 12px;font-family:{MONO};font-size:34px;line-height:1;font-weight:600;letter-spacing:10px;color:#4338ca;">{code}</td>
              </tr></table>
            </td></tr>
            <tr><td style="padding:4px 32px 0;font-family:{FONT};font-size:13px;line-height:1.6;color:#71717a;">
              Expires in {minutes} minutes. Never share this code: StudyBuddy will never ask you for it.
            </td></tr>"""
    page = _layout(
        site_url=site_url,
        preheader=f"Your code is {code}. It expires in {minutes} minutes.",
        heading="Your verification code",
        intro="Enter this code on StudyBuddy to confirm your NTHU email address.",
        body_html=body,
        footer_note="Didn't try to sign in? You can safely ignore this email. Nothing changes without the code.",
    )
    text = (
        f"Your StudyBuddy verification code is {code}\n\n"
        f"Enter it on StudyBuddy to confirm your NTHU email address. It expires in {minutes} minutes.\n"
        "Never share this code: StudyBuddy will never ask you for it.\n\n"
        "Didn't try to sign in? You can safely ignore this email.\n\n"
        f"StudyBuddy · {site_url}"
    )
    return f"{code} is your StudyBuddy verification code", page, text


def notification_email(headline, body_text, link, site_url, cta_label="Open StudyBuddy"):
    """Activity email (requests, sessions). Returns (html, text). Never include email addresses."""
    page = _layout(
        site_url=site_url,
        preheader=body_text[:140],
        heading=headline,
        intro=body_text,
        cta=(cta_label, link),
        footer_note="You're getting this because you have a StudyBuddy account.",
    )
    text = f"{headline}\n\n{body_text}\n\n{cta_label}: {link}\n\nStudyBuddy · {site_url}"
    return page, text
