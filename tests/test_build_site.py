import json
import os
import subprocess
import tempfile
import unittest

from src import build_site


class TestBuildSite(unittest.TestCase):
    def test_normalize_url(self):
        self.assertEqual(
            build_site.normalize_url("HTTPS://Example.COM/portfolio/"),
            "https://example.com/portfolio",
        )
        self.assertEqual(
            build_site.normalize_url("http://Example.COM/", include_scheme=False),
            "example.com",
        )

    def test_parse_git_history_preserves_original_added_date(self):
        stream = [
            "@@COMMIT 2024-01-10T10:00:00Z",
            "+++ b/README.md",
            "+- [Alice Smith](https://alice.dev) [Front-end]",
            "@@COMMIT 2025-05-01T12:00:00Z",
            "+++ b/README.md",
            "+- [Alice Smith](https://alice.dev) [Frontend Engineer]",
            "+- [Bob Jones](https://bob.dev) [AI Engineer]",
        ]
        by_exact, by_schemeless, by_name = build_site.parse_git_history_stream(stream)

        self.assertEqual(by_exact["https://alice.dev"], ("2024-01-10T10:00:00Z", 0))
        self.assertEqual(by_schemeless["alice.dev"], ("2024-01-10T10:00:00Z", 0))
        self.assertEqual(by_name["alice smith"], ("2024-01-10T10:00:00Z", 0))
        self.assertEqual(by_exact["https://bob.dev"], ("2025-05-01T12:00:00Z", 2))

    def test_attach_dates_uses_schemeless_and_unique_name_fallbacks(self):
        history_maps = (
            {"https://alice.dev": ("2024-01-01T00:00:00Z", 0)},
            {"alice.dev": ("2024-01-01T00:00:00Z", 0), "bob.dev": ("2024-02-01T00:00:00Z", 1)},
            {"alice smith": ("2024-01-01T00:00:00Z", 0), "carol white": ("2024-03-01T00:00:00Z", 2)},
        )
        portfolios = [
            {"name": "Alice Smith", "url": "http://alice.dev/"},
            {"name": "Bob Jones", "url": "https://bob.dev"},
            {"name": "Carol White", "url": "https://carol.io"},
            {"name": "Dave Brown", "url": "https://dave.dev"},
        ]

        enriched = build_site.attach_dates(
            portfolios,
            history_maps,
            fallback_date="2026-01-01T00:00:00Z",
        )

        self.assertEqual(enriched[0]["addedAt"], "2024-01-01T00:00:00Z")
        self.assertEqual(enriched[1]["addedAt"], "2024-02-01T00:00:00Z")
        self.assertEqual(enriched[2]["addedAt"], "2024-03-01T00:00:00Z")
        self.assertEqual(enriched[3]["addedAt"], "2026-01-01T00:00:00Z")

    def test_build_site_data_end_to_end_git_repo(self):
        with tempfile.TemporaryDirectory() as td:
            readme_path = os.path.join(td, "README.md")
            output_path = os.path.join(td, "site", "data.json")

            def git(*args, env=None):
                subprocess.run(
                    ["git", "-C", td, *args],
                    check=True,
                    capture_output=True,
                    text=True,
                    env=env,
                )

            git("init")
            git("config", "user.name", "Test User")
            git("config", "user.email", "test@example.com")

            with open(readme_path, "w", encoding="utf-8") as f:
                f.write("# Portfolios\n\n- [First Dev](https://first.dev) [Backend]\n")
            git("add", "README.md")
            env1 = os.environ.copy()
            env1["GIT_AUTHOR_DATE"] = "2023-03-01T10:00:00Z"
            env1["GIT_COMMITTER_DATE"] = "2023-03-01T10:00:00Z"
            git("commit", "-m", "Add first portfolio", env=env1)

            with open(readme_path, "w", encoding="utf-8") as f:
                f.write(
                    "# Portfolios\n\n"
                    "- [First Dev](https://first.dev) [Backend Engineer]\n"
                    "- [Second Dev](https://second.dev) [Frontend]\n"
                )
            git("add", "README.md")
            env2 = os.environ.copy()
            env2["GIT_AUTHOR_DATE"] = "2025-08-15T15:30:00Z"
            env2["GIT_COMMITTER_DATE"] = "2025-08-15T15:30:00Z"
            git("commit", "-m", "Add second portfolio and update first tagline", env=env2)

            payload = build_site.build_site_data(
                readme_path=readme_path,
                output_path=output_path,
                repo_root=td,
            )

            self.assertEqual(payload["count"], 2)
            with open(output_path, "r", encoding="utf-8") as f:
                saved = json.load(f)

            by_name = {item["name"]: item for item in saved["portfolios"]}
            self.assertTrue(by_name["First Dev"]["addedAt"].startswith("2023-03-01T10:00:00"))
            self.assertEqual(by_name["First Dev"]["tagline"], "Backend Engineer")
            self.assertTrue(by_name["Second Dev"]["addedAt"].startswith("2025-08-15T15:30:00"))
            self.assertLess(by_name["First Dev"]["addedOrder"], by_name["Second Dev"]["addedOrder"])

    def test_extract_og_image_from_html_priority_and_relative_resolution(self):
        html_doc = """<!doctype html>
        <html>
          <head>
            <meta content="/assets/twitter.png" name="twitter:image">
            <meta property="og:image" content="/og-cover.png?v=2">
          </head>
          <body>
            <meta property="og:image:secure_url" content="https://ignored.example/body.png">
          </body>
        </html>"""
        self.assertEqual(
            build_site.extract_og_image_from_html(html_doc, "https://dev.example/portfolio"),
            "https://dev.example/og-cover.png?v=2",
        )

        twitter_only = '<head><meta name="twitter:image" content="https://cdn.example/tw.jpg"></head>'
        self.assertEqual(
            build_site.extract_og_image_from_html(twitter_only, "https://dev.example"),
            "https://cdn.example/tw.jpg",
        )

        unsafe_scheme = '<head><meta property="og:image" content="javascript:alert(1)"></head>'
        self.assertIsNone(build_site.extract_og_image_from_html(unsafe_scheme, "https://dev.example"))

    def test_enrich_og_images_uses_cache_on_repeat_runs(self):
        with tempfile.TemporaryDirectory() as td:
            cache_path = os.path.join(td, "og-cache.json")
            calls = []

            def fake_fetcher(url, _timeout):
                calls.append(url)
                if "first.dev" in url:
                    return "https://first.dev/og.png"
                return None

            batch_1 = [
                {"name": "First", "url": "https://first.dev"},
                {"name": "Second", "url": "https://second.dev"},
            ]
            fetched_1, previews_1 = build_site.enrich_og_images(
                batch_1,
                cache_path=cache_path,
                fetcher=fake_fetcher,
            )
            self.assertEqual(fetched_1, 2)
            self.assertEqual(previews_1, 1)
            self.assertEqual(batch_1[0]["ogImage"], "https://first.dev/og.png")
            self.assertNotIn("ogImage", batch_1[1])

            batch_2 = [
                {"name": "First", "url": "https://first.dev/"},
                {"name": "Second", "url": "https://second.dev"},
            ]
            fetched_2, previews_2 = build_site.enrich_og_images(
                batch_2,
                cache_path=cache_path,
                fetcher=fake_fetcher,
            )
            self.assertEqual(fetched_2, 0)
            self.assertEqual(previews_2, 1)
            self.assertEqual(len(calls), 2)
            self.assertEqual(batch_2[0]["ogImage"], "https://first.dev/og.png")


if __name__ == "__main__":
    unittest.main()
