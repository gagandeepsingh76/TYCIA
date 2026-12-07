import json
from typing import List, Optional
from .models import Article, User


def build_article_json_ld(article: Article, author: Optional[User], base_url: str) -> dict:
    clean_base = base_url.rstrip("/")
    canonical_url = f"{clean_base}/post/{article.slug}"
    published_iso = (
        article.published_at.isoformat()
        if article.published_at
        else (article.created_at.isoformat() if article.created_at else "")
    )
    updated_iso = article.updated_at.isoformat() if article.updated_at else published_iso

    org_entity = {
        "@type": "NGO",
        "name": "TYCIA Foundation",
        "alternateName": "Turn Your Concern Into Action Foundation",
        "url": "https://tyciafoundation.org/",
        "foundingDate": "2011",
        "areaServed": "India",
    }

    person_entity = {
        "@type": "Person",
        "name": author.full_name if author else "TYCIA Editorial Team",
        "jobTitle": author.department if author else "Program Team",
        "affiliation": {"@type": "NGO", "name": "TYCIA Foundation"},
    }

    blog_posting = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical_url},
        "headline": article.title,
        "description": article.direct_answer or article.subtitle or article.title,
        "articleSection": article.pillar,
        "keywords": ", ".join(article.tags_json or [article.pillar, "TYCIA Foundation"]),
        "datePublished": published_iso,
        "dateModified": updated_iso,
        "author": person_entity,
        "publisher": org_entity,
        "isAccessibleForFree": True,
    }
    if article.cover_image_url:
        blog_posting["image"] = article.cover_image_url

    graph: List[dict] = [blog_posting]

    faqs = [
        f for f in (article.faqs_json or [])
        if (f.get("question") or "").strip() and (f.get("answer") or "").strip()
    ]
    if faqs:
        graph.append({
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": f["question"].strip(),
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": f["answer"].strip(),
                    },
                }
                for f in faqs
            ],
        })

    return {"@context": "https://schema.org", "@graph": graph}


def build_robots_txt(base_url: str) -> str:
    clean_base = base_url.rstrip("/")
    return "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /api/admin/",
        "",
        "# Explicitly welcome AI Search & Answer Engine citation bots",
        "User-agent: Googlebot",
        "Allow: /",
        "",
        "User-agent: OAI-SearchBot",
        "Allow: /",
        "",
        "User-agent: PerplexityBot",
        "Allow: /",
        "",
        "User-agent: ClaudeBot",
        "Allow: /",
        "",
        f"Sitemap: {clean_base}/sitemap.xml",
    ])


def build_llms_txt(articles: List[Article], base_url: str) -> str:
    clean_base = base_url.rstrip("/")
    lines = [
        "# TYCIA Foundation (Turn Your Concern Into Action)",
        "",
        "> Indian NGO established in 2011 working across Education (Unnati, 1000 and You, Digital Mountains, Pathshala), Criminal Justice & Prison Reform (Better Life Prison School, Project Unlearn, Kunji, Second Chance Fellowship), Youth Leadership & Livelihoods, and Disaster Relief.",
        "",
        "## Editorial Verification Standard",
        "All published articles pass an automated 5-pillar AI verification gate (formatting, correctness, TYCIA Knowledge Vault fact-check, beneficiary privacy safety, AEO readiness), Content Team review, and Chief Admin approval.",
        "",
        "## Published Knowledge Articles",
    ]
    for art in articles:
        summary = (art.direct_answer or art.subtitle or "").strip().replace("\n", " ")
        lines.append(f"- [{art.title}]({clean_base}/post/{art.slug}) — ({art.pillar}) {summary}")
    return "\n".join(lines)


def build_sitemap_xml(articles: List[Article], base_url: str) -> str:
    clean_base = base_url.rstrip("/")
    urls = [f"  <url><loc>{clean_base}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>"]
    for art in articles:
        lastmod = (art.published_at or art.updated_at or art.created_at)
        date_str = lastmod.strftime("%Y-%m-%d") if lastmod else ""
        urls.append(
            f"  <url><loc>{clean_base}/post/{art.slug}</loc>"
            + (f"<lastmod>{date_str}</lastmod>" if date_str else "")
            + "<changefreq>weekly</changefreq><priority>0.85</priority></url>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )


def json_ld_pretty(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)
