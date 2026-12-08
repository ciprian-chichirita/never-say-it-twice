**Their words:**

it seems it got cloned using https instead of ssh, can we do something about it?

**What I did:**

- I checked the remotes. `origin`, their own repo, already uses SSH. The folder was first cloned from the Proxify starter over HTTPS, and `main` still tracks `starter/main`, so a plain `git push` would try the starter over HTTPS. Nothing has been pushed yet, and the repo is still private.
- I turned off pushing to the `starter` remote, which is a setting in this repo only. A plain `git push` can no longer reach Proxify's starter repo; fetching from it still works.
- I told them to push once with `git push -u origin main`. That uses SSH and makes `origin` the default for later pushes.

**Files changed:** this entry; also the repo's local git config (the push URL of `starter`).

**Where it stands:** Waiting for them to push and make the repo public.
