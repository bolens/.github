# Implementation plan

The draft packet codec and collector live in `scripts/native-reports.py` with
adversarial tests in `tests/test_native_reports.py`. Finish the control workflow,
review the fixed candidate independently and validate a representative caller.

Native jobs use the immutable published helper revision and verified SHA-256;
new helper pins are maintained by the consuming repository owner through reviewed
PRs. They write packets to persistent public native logs without credentials.
The default-branch-only `native-reports.yml` collector uses the hosted artifact
service, never checks out a caller, and passes its read-only token only to state
retrieval. Reports are opaque untrusted files, never executable inputs. Source
identity and pipeline status come from the server, not producer assertions.

Constitution: minimal additive interface; immutable actions; least privilege;
no existing caller changes. Current allowlist is GitHub PS Profile (39, forge 2)
and Gitea Asking NG application (41, forge 1). GitHub Asking's distinct scaffold
is not the application. Private repositories are unsupported.

The optional history job downloads only its own successful collection artifact.
Its separate contents-write credential reaches only the trusted generic publisher.
Workflow policy selects source41/forge1, the CSS monthly label and two metric paths.
The publisher copies bounded opaque bytes into a data-only Git tree with a source
manifest. An atomic non-forced ref update preserves older snapshots and rejects
concurrent rollback. It never runs consumer code or parses metric payloads.
