#!/usr/bin/env python3
"""
Script to patch pipeline.py to add 'why this matters' blurbs.
Run this to apply the patch, then revert if needed.
"""

import re

with open('/home/ec2-user/newsletter/pipeline.py', 'r') as f:
    content = f.read()

# 1. Add the why_this_matters function after summarize_article
new_function = '''
def why_this_matters(title, summary, category):
    """Generate a one-liner explaining why this article matters to Halal Tech Daily audience."""
    t = title.lower()
    s = summary.lower()

    # AI & Agents
    if "🤖" in category:
        if "openai" in t or "anthropic" in t or "google" in t or "gemini" in t:
            return "Big AI players are reshaping how we build — here's what it means for developers."
        if "agent" in t or "agents" in t:
            return "AI agents are the next big thing in automation — this matters for every builder."
        if "llm" in t or "gpt" in t or "model" in t:
            return "New model capabilities = new possibilities for your projects."
        return "AI is moving fast — this is worth knowing about."

    # Startups & Funding
    if "🚀" in category:
        if "muslim" in t or "islamic" in t or "halal" in t or "ummah" in t:
            return "Muslim founders making moves — this is our story too."
        if "india" in t or "indian" in t or "desi" in t:
            return "Indian tech ecosystem growth affects opportunities for all of us."
        if "uae" in t or "dubai" in t or "gcc" in t or "saudi" in t or "mena" in t:
            return "MENA tech is booming — opportunities for Muslim builders everywhere."
        if "funding" in t or "raised" in t or "series" in t:
            return "More funding flowing = more opportunities in the ecosystem."
        return "Startup news that shapes the landscape we build in."

    # MENA & Asia Tech
    if "🌍" in category:
        return "Tech growth in Muslim-majority regions = opportunities for the ummah."

    # Dev Tools & Engineering
    if "🛠️" in category:
        if "open source" in t or "github" in t:
            return "Open source is how we build together — this affects your toolkit."
        if "python" in t or "javascript" in t or "rust" in t:
            return "Language updates that could change how you write code."
        if "docker" in t or "kubernetes" in t or "deploy" in t:
            return "DevOps updates that make shipping easier."
        return "A tool or update worth having on your radar."

    # Security
    if "🔒" in category:
        return "Security news you can't afford to ignore — protect your work and users."

    # Big Tech
    if "🏢" in category:
        return "Big tech moves that shape the ecosystem we all build on."

    # Cloud & Infrastructure
    if "☁️" in category:
        return "Infrastructure changes that affect how we deploy and scale."

    # General
    return "Worth knowing if you care about tech's direction."


'''

# Insert after summarize_article function
content = content.replace(
    "def categorize(title):",
    new_function + "def categorize(title):"
)

# 2. Update summarize_article to also return why_this_matters
old_summarize_call = "            summary = summarize_article(a)"
new_summarize_call = """            summary = summarize_article(a)
            why_matters = why_this_matters(a["title"], a.get("summary", ""), cat)"""

content = content.replace(old_summarize_call, new_summarize_call)

# 3. Update the articles_html template to include why_matters
old_article_template = '''                    <tr><td style="padding:16px 0; border-bottom:1px solid #1a1a1a;">
                        <table width="100%" cellpadding="0" cellspacing="0">
                            <tr><td style="padding-bottom:6px;">
                                <span style="color:#4ade80; font-size:12px; font-weight:600; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{article_num}.</span>
                                <a href="{a['url']}" style="color:#f0f0f0; text-decoration:none; font-size:16px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                            </td></tr>
                            <tr><td style="color:#999; font-size:14px; line-height:1.6; padding-bottom:8px; font-family:Georgia,'Times New Roman',serif;">{summary}</td></tr>
                            <tr><td style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</td></tr>
                        </table>
                    </td></tr>'''

new_article_template = '''                    <tr><td style="padding:16px 0; border-bottom:1px solid #1a1a1a;">
                        <table width="100%" cellpadding="0" cellspacing="0">
                            <tr><td style="padding-bottom:6px;">
                                <span style="color:#4ade80; font-size:12px; font-weight:600; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{article_num}.</span>
                                <a href="{a['url']}" style="color:#f0f0f0; text-decoration:none; font-size:16px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                            </td></tr>
                            <tr><td style="color:#999; font-size:14px; line-height:1.6; padding-bottom:4px; font-family:Georgia,'Times New Roman',serif;">{summary}</td></tr>
                            <tr><td style="color:#4ade80; font-size:13px; line-height:1.5; padding-bottom:8px; font-family:Georgia,'Times New Roman',serif; font-style:italic;">💡 {why_matters}</td></tr>
                            <tr><td style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</td></tr>
                        </table>
                    </td></tr>'''

content = content.replace(old_article_template, new_article_template)

# 4. Update the spotlight template too
old_spotlight_items = '''        for a in muslim_tech_articles[:4]:
            summary = summarize_article(a)
            source = a.get("source", "")
            spotlight_items += f"""
            <tr><td style="padding:14px 0; border-bottom:1px solid #1a1a1a;">
                <a href="{a['url']}" style="color:#f0f0f0; text-decoration:none; font-size:15px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                <p style="color:#888; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{summary}</p>
                <span style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</span>
            </td></tr>"""

            spotlight_items += f\"\"\"
            <tr><td style="padding:14px 0; border-bottom:1px solid #1a1a1a;">
                <a href="{a['url']}" style="color:#f0f0f0; text-decoration:none; font-size:15px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                <p style="color:#888; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{summary}</p>
                <p style="color:#fbbf24; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,'Times New Roman',serif; font-style:italic;">💡 {why_matters}</p>
                <span style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</span>
            </td></tr>"""'''

content = content.replace(
    old_spotlight_items,
    new_spotlight_items
)

# Also update the spotlight section to call why_this_matters
old_spotlight_loop = '''    if muslim_tech_articles:
        spotlight_items = ""
        for a in muslim_tech_articles[:4]:
            summary = summarize_article(a)
            source = a.get("source", "")'''

new_spotlight_loop = '''    if muslim_tech_articles:
        spotlight_items = ""
        for a in muslim_tech_articles[:4]:
            summary = summarize_article(a)
            why_matters = why_this_matters(a["title"], a.get("summary", ""), "🌍 MENA & Asia Tech")
            source = a.get("source", "")'''

content = content.replace(old_spotlight_loop, new_spotlight_loop)

with open('/home/ec2-user/newsletter/pipeline.py', 'w') as f:
    f.write(content)

print("✅ pipeline.py patched successfully!")
print("Added: why_this_matters() function with category-aware one-liners")
print("Added: 💡 why_matters blurb under each article in email")
