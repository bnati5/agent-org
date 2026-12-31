# Security and responsible reporting

Agent Org is intended for one trusted operator on a private workstation. The local web proxy can attach privileged credentials. Do not expose the UI, API or model gateway to public networks. Use separate gateway and human tokens and keep runtime data out of Git.

Browser isolation and public-target checks limit access to private services. Web content, generated text and downloaded artifacts remain untrusted. Do not assume a draft is accurate or a redacted report is anonymous.

If you suspect a security problem, contact the repository owner privately through the channel used to arrange access. Include the revision, affected component, expected behavior and a minimal example using fictional data. Do not post credentials, real prompts, raw logs or private URLs in issues or pull requests.

If a credential was disclosed, revoke it at the provider before replacing the local value. If an external action stopped mid-flight, confirm the actual result before retrying.
