# Boxenstopp SEO regression guard

This read-only guard compares two Git commits. It never deploys changes, makes web requests, or edits files. Run it from a full clone of the corresponding repository:

```sh
python3 .github/scripts/seo_guard.py BASE_SHA HEAD_SHA --host boxenstopp-hn.de
```

For the Gutachter repository use `--host gutachter-boxenstopp.de`.

Exit code 0 means no monitored regression was found; 1 means a blocking finding; 2 means the check could not run. Review any intentional change to routing/indexing separately and document the reason. Do not ignore a failure. The check compares existing metadata and newly unresolved local paths; it is not a full site audit. It does not validate live HTTP responses, links served by custom rewrites, JavaScript-generated links, image srcset, actual Google indexing, or mobile appearance. Preserve existing manual live and regression checks. New/deleted HTML pages and protected config changes require review.

Public work repo: the pull-request workflow runs with read-only permissions and no deployment. Private Gutachter repo: run locally until a future decision on GitHub Actions usage/costs. No branch protection or settings are changed by these files. A green check is not sufficient for publication; explicit approval and live checks are still required.
