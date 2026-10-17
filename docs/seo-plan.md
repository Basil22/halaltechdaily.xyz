# SEO Implementation Plan

## 1. Technical SEO Foundation (Remaining)
- **Task**: Implement `NewsArticle` Schema Markup on Archive/Edition Templates.
- **Approach**:
    - Add a `<script type="application/ld+json">` block in `archive_detail.html` (and potentially the newsletter template if rendered on the web).
    - Map the content (Date, Title, "Halal Tech Daily") to the schema structure.
    - Validate using Google's Rich Results Test tool.

## 2. Content Optimization (Remaining)
- **Task**: Create evergreen "Hub" pages for recurring themes to improve long-tail search ranking.
- **Approach**:
    - Identify top-performing topics/themes from previous editions (e.g., "AI Ethics," "Muslim Startups," "Tech & Productivity").
    - Create a new `/hub/<theme_key>` route in `app.py`.
    - Create a `templates/hub.html` template.
    - Aggregate relevant past newsletter articles based on tags/categories into these hub pages.
    - Add these Hub pages to the `sitemap.xml`.
