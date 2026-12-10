# Respond Eval: Postmortem Shortlist

Candidates for the cases in `2026-12-10-respond-eval-design.md`. This list is for picking. It does not draft cases or answer keys.

## Criteria

- Public postmortem with an identified trigger.
- A usable timeline: times or a clear order for the change (when there is one), the start of impact, and detection. "Good" means all three are stated. "Partial" means at least one is missing, and the note says which.
- Change-caused group: the trigger was a deploy, a config push or a feature flag. Same-service and dependency causes are mixed.
- Not-visible group: the trigger was outside any change a deploy tool would record. This covers an upstream provider, hardware, a traffic surge, a cloud region issue, and two cases of an automatic OS update that never went through change tooling.
- Every page listed here was fetched and read on 2026-12-10. Dates come from the page itself or its metadata.

## Cutoff

The default model is claude-sonnet-4. Anthropic's Transparency Hub (https://www.anthropic.com/transparency), in its Claude Opus 4 and Claude Sonnet 4 section, gives a training data cutoff of March 2025 and a reliable knowledge cutoff of January 2025. The models overview page (https://platform.claude.com/docs/en/about-claude/models/overview) lists Sonnet 4 as retired and points to the Transparency Hub for cutoffs.

This list uses the training data cutoff, March 2025. "Post-cutoff: yes" means published on or after 2025-04-01. A page published in March 2025 counts as "no".

Counts: 22 change-caused, 10 not visible, 20 post-cutoff (14 and 6).

## Change-caused

| # | Organization | Title | URL | Published | Incident | Trigger | Cause in | Timeline | Post-cutoff | Why it fits / what's tricky |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Cloudflare | Cloudflare outage on November 18, 2025 | https://blog.cloudflare.com/18-november-2025-outage/ | 2025-11-18 | 2025-11-18 | config | dependency | good | yes | Database permission change at 11:05, errors at 11:28, first automated test alert at 11:31. The change is in the database, not the proxy that failed. Early responders suspected an attack. |
| 2 | Cloudflare | Cloudflare outage on December 5, 2025 | https://blog.cloudflare.com/5-december-2025-outage/ | 2025-12-05 | 2025-12-05 | config | same service | good | yes | Two changes in the window: a gradual WAF buffer rollout and a global config change at 08:47. The global one is the cause. Alerts at 08:50. |
| 3 | Cloudflare | Cloudflare 1.1.1.1 incident on July 14, 2025 | https://blog.cloudflare.com/cloudflare-1-1-1-1-incident-on-july-14-2025/ | 2025-07-15 | 2025-07-14 | config | dependency | good | yes | Config change to an unrelated service at 21:48 withdrew resolver prefixes. Alerts at 22:01. A BGP hijack seen at the same time was not the cause. |
| 4 | Google Cloud | Multiple GCP and Workspace products 503s (Service Control) | https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW | 2025-06-13 | 2025-06-12 | config | dependency | good | yes | Policy change around 10:45 PDT, impact at 10:49 to 10:51. A code rollout on May 29 held the latent bug. Mini report and full report differ on some times. |
| 5 | Cloudflare | Cloudflare outage on February 20, 2026 | https://blog.cloudflare.com/cloudflare-outage-february-20-2026/ | 2026-02-21 | 2026-02-20 | deploy | dependency | good | yes | Addressing API release at 17:46, impact at 17:56, first engagement at 18:13. Products failed because a shared addressing service withdrew their prefixes. |
| 6 | Cloudflare | Route leak incident on January 22, 2026 | https://blog.cloudflare.com/route-leak-incident-january-22-2026/ | 2026-01-23 | 2026-01-22 | config | same service | good | yes | Routing policy merged at 19:52, automation applied it at 20:25, investigation at 20:40. Detection was by people, not an alert. The merge and the apply are 33 minutes apart. |
| 7 | Spotify | Incident report: Spotify outage on April 16, 2025 | https://engineering.atspotify.com/2025/5/incident-report-spotify-outage-on-april-16-2025 | 2025-05-09 | 2025-04-16 | config | same service | good | yes | Envoy filter order change at 12:18, alarms at 12:20. Simple and clean. Client retries and a memory limit made recovery slow. |
| 8 | Cloudflare | Deep dive into Cloudflare's Sept 12 dashboard and API outage | https://blog.cloudflare.com/deep-dive-into-cloudflares-sept-12-dashboard-and-api-outage/ | 2025-09-13 | 2025-09-12 | deploy | dependency | partial | yes | Two deploys: dashboard release at 16:32 and Tenant Service at 17:50. Impact at 17:57. No alert time. Hard: the closest deploy compounded it, but the earlier dashboard release is named as the trigger. |
| 9 | CircleCI | Post-incident report: April 4, 2025 UI loading and build triggering issues | https://discuss.circleci.com/t/post-incident-report-april-4-2025-circleci-ui-loading-build-triggering-issues/53208 | 2025-05-02 | 2025-04-04 | config | dependency | good | yes | WAF rule changed at 00:16 outside Terraform, alert at 00:26. Found via drift detection. The author must decide if a manual change shows up as a signal at all. |
| 10 | Microsoft Azure | PIR 7QL5-Z50: Azure OpenAI Service, Sweden Central | https://azure.status.microsoft/en-us/status/history/ (tracking ID 7QL5-Z50) | 2026-09-29 | 2026-09-29 | deploy | dependency | good | yes | Internal service deploy at about 09:38 cleared caches. Impact at 10:03, monitoring alert at 10:17. Cause is an upstream internal service. |
| 11 | Microsoft Azure | PIR 7Q30-010: Network gateway degradation in multiple regions | https://azure.status.microsoft/en-us/status/history/ (tracking ID 7Q30-010) | 2026-09-30 | 2026-09-30 | deploy | same service | partial | yes | A paused gateway OS update resumed in many regions. Impact at 20:30, alert at 20:43. No time for when the update resumed. Also cites an earlier change. |
| 12 | GitHub | GitHub Availability Report: September 2025 (Sep 15 incident) | https://blog.github.com/news-insights/company-news/github-availability-report-september-2025/ | 2025-10-08 | 2025-09-15 | flag | dependency | partial | yes | Flag partly rolled out to a global rate limiter. Impact 17:55, flag reverted 18:20. No change or detection time; order is clear from the text. |
| 13 | GitHub | GitHub Availability Report: May 2025 (May 1 incident) | https://blog.github.com/news-insights/company-news/github-availability-report-may-2025/ | 2025-06-11 | 2025-05-01 | flag | dependency | partial | yes | Flag added a header that broke uploads to a third-party provider (CORS). Impact 22:09, flag rolled back 22:56. No change or detection time. |
| 14 | LaunchDarkly | What happened, what we learned, and how we're improving | https://launchdarkly.com/blog/what-happened-what-we-learned-and-how-were-improving/ | 2025-10-28 | 2025-10-20 | config | same service | partial | yes | Phase two only: an internal change at 11:48 PT broke flag delivery right after the AWS outage. No detection time. Hard: the AWS outage is an obvious wrong answer. |
| 15 | Cloudflare | Cloudflare incident on March 21, 2025 | https://blog.cloudflare.com/cloudflare-incident-march-21-2025/ | 2025-03-25 | 2025-03-21 | config | same service | good | no | Credential rotation steps at 19:49, 20:19 and 20:37. Impact at 21:38, alert at 21:45. The cause is 61 minutes before impact, outside a 30-minute lookback. |
| 16 | Cloudflare | Cloudflare incident on February 6, 2025 | https://blog.cloudflare.com/cloudflare-incident-on-february-6-2025/ | 2025-02-07 | 2025-02-06 | config | same service | good | no | Operator disabled the R2 Gateway at 08:12 during an abuse report. Impact 08:14, alert 08:17. The change is an admin action, not a deploy. |
| 17 | Cloudflare | Cloudflare incident on June 20, 2024 | https://blog.cloudflare.com/cloudflare-incident-on-june-20-2024/ | 2024-06-26 | 2024-06-20 | config | same service | good | no | DDoS rule rolled out 14:14 to 17:06, first failure 17:47, auto incident 18:04. A separate backbone congestion event overlaps the window. |
| 18 | Cloudflare | Cloudflare incident on October 30, 2023 | https://blog.cloudflare.com/cloudflare-incident-on-october-30-2023/ | 2023-11-01 | 2023-10-30 | deploy | dependency | good | no | Workers KV deploy at 18:58, alerts at 19:40, impact at 19:54. Many products failed through KV. The rollback attempt is what spread the impact. |
| 19 | Cloudflare | Cloudflare incident on January 24, 2023 | https://blog.cloudflare.com/cloudflare-incident-on-january-24th-2023/ | 2023-01-25 | 2023-01-24 | deploy | dependency | good | no | Access release at 16:55, impact at 17:50, alert from a drop in device posture uploads. R2, Images and Cache Purge failed through service tokens. Cause is 55 minutes before impact. |
| 20 | Cloudflare | Cloudflare outage on June 21, 2022 | https://blog.cloudflare.com/cloudflare-outage-on-june-21-2022/ | 2022-06-21 | 2022-06-21 | config | same service | good | no | Network policy change reached the spines at 06:27, impact at once, incident at 06:32. Classic and clean. |
| 21 | Fastly | Summary of June 8 outage | https://www.fastly.com/blog/summary-of-june-8-outage | 2021-06-08 | 2021-06-08 | config | same service | partial | no | A deploy on May 12 held the bug. A customer config push "early June 8" set it off. Onset 09:47, detected 09:48. Hard: the cause is a customer change, and the deploy is weeks old. |
| 22 | CrowdStrike | Falcon content update remediation and guidance hub (Channel File 291) | https://www.crowdstrike.com/falcon-content-update-remediation-and-guidance-hub/ | 2024-07-24 (PIR), 2024-08-06 (RCA) | 2024-07-19 | config | dependency | partial | no | Content update released 04:09 UTC, reverted 05:27. No detection time. Best framed from a customer's side, with the vendor update as a dependency change. |

## Not visible

| # | Organization | Title | URL | Published | Incident | Trigger | Cause in | Timeline | Post-cutoff | Why it fits / what's tricky |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Cloudflare | Cloudflare service outage June 12, 2025 | https://blog.cloudflare.com/cloudflare-service-outage-june-12-2025/ | 2025-06-12 | 2025-06-12 | external | dependency | good | yes | Third-party cloud storage behind Workers KV failed. Impact 17:52, alert 18:05. The same Google Cloud outage as change-caused #4, seen from a customer. |
| 2 | Cloudflare | Cloudflare incident on August 21, 2025 | https://blog.cloudflare.com/cloudflare-incident-on-august-21-2025/ | 2025-08-22 | 2025-08-21 | external | dependency | good | yes | One customer's traffic surge saturated AWS peering. Impact 16:27, congestion alert 16:44. No changes in the window, so decoys carry the test. |
| 3 | AWS | Summary of the Amazon DynamoDB service disruption in the Northern Virginia (us-east-1) region | https://aws.amazon.com/message/101925/ | not stated on page | 2025-10-19 to 2025-10-20 | infra | same service | partial | yes | Latent race in DNS automation, no deploy. Impact 23:48 PDT, cause found 00:38. No alert time. Publish date is not on the page; it must postdate the incident. |
| 4 | incident.io | Service disruption on October 20th, 2025 | https://incident.io/blog/service-disruption-october-20th-2025 | 2025-10-22 | 2025-10-20 | external | dependency | good | yes | AWS us-east-1 hit third-party providers. Impact 07:17, page 07:21. Responders shipped changes during the incident, which are tempting wrong answers. |
| 5 | Heroku | Summary of June 10 outage | https://www.heroku.com/blog/summary-of-june-10-outage/ | 2025-06-15 | 2025-06-10 | infra | same service | partial | yes | Automatic OS update restarted host networking; it was not in change tooling. Impact and detection at 06:00, cause found 13:42. No time for the update itself. |
| 6 | GitHub | GitHub availability report: October 2026 (Oct 5 incident) | https://blog.github.com/news-insights/company-news/github-availability-report-october-2026/ | 2026-11-12 | 2026-10-05 | external | dependency | partial | yes | Cloud provider networking failure. Impact 19:11, alerts with no time. Same report has a config case on Oct 7 if a third flag or config case is needed. |
| 7 | Cloudflare | Post mortem on the Cloudflare control plane and analytics outage | https://blog.cloudflare.com/post-mortem-on-cloudflare-control-plane-and-analytics-outage/ | 2023-11-04 | 2023-11-02 | infra | dependency | good | no | Third-party data center lost power. Impact and router alerts at 11:44. Power-source changes earlier that day were not visible to Cloudflare. |
| 8 | Google Cloud | europe-west2 cooling failure | https://status.cloud.google.com/incidents/fmEL9i2fArADKawkZAa2 | 2022-07-29 | 2022-07-19 | infra | same service | good | no | Cooling failure in one zone during a heat wave. Alert 06:33 PDT, storage impact 07:18. A routing change made during the response widened the impact. |
| 9 | Slack | Slack's outage on January 4th, 2021 | https://slack.engineering/slacks-outage-on-january-4th-2021/ | 2021-02-01 | 2021-01-04 | external | dependency | partial | no | AWS Transit Gateways did not scale for the post-holiday surge. Responders rolled back that day's changes, which were not the cause. Good decoy story. Times are approximate. |
| 10 | Datadog | 2023-03-08 incident: infrastructure connectivity issue affecting multiple regions | https://www.datadoghq.com/blog/2023-03-08-multiregion-infrastructure-connectivity-issue/ | 2023-05-16 | 2023-03-08 | infra | same service | good | no | Automatic systemd security update at 06:00 UTC via a legacy channel, impact 06:03, alert about 3 minutes later. It bypassed change tooling, so no signal shows it. |

## Notes for picking

- Change-caused #4 and not-visible #1 are the same Google Cloud incident from two sides. Pick one, or use both on purpose.
- Not-visible #5 and #10 are changes, but ones that no deploy tool recorded. They fit `cause_visible: false` only if the case models what responders could see. They are the hardest cases in this list.
- Change-caused #15 and #19 have the cause more than 30 minutes before impact. With the default lookback, correlate would not see the cause.
- The two Azure PIRs are on the status history page, filtered by tracking ID. The page does not give them separate URLs.

## Considered and dropped

- Cloudflare, November 14, 2024 lost logs: no timestamps.
- Mozilla, 2019 add-ons certificate expiry: no timeline in the post-mortem post.
- Cloudflare, July 17, 2020 backbone: no detection time and no change time.
- GitHub, February 2026 report: change and detection times missing for every incident.
- Datadog, September 2020: the latent change has no date beyond "late August".
- Slack, February 22, 2022: impact, detection and change are all "just after 6 a.m.".
- AWS Lambda, June 13, 2023 and Discord, October 13, 2017: usable, but cut to keep the list near 30.
