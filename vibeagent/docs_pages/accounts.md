# Accounts and sign-in

You sign in to the hosted site with GitHub or Google. There are no passwords to create.

## What signing in shares

Signing in tells the site who you are, and nothing more.

| Provider | What the site receives | What it cannot do |
|---|---|---|
| GitHub | Your username, display name and primary verified email | Read private repositories, or write anything to GitHub |
| Google | Your name and verified email | See any other Google data |

With GitHub, the site also lists your public repositories and their branches so you can pick from dropdowns. That uses only what is already public.

## GitHub and Google are separate accounts

An account belongs to the provider you signed in with. If you sign in with GitHub one day and Google the next, you get two accounts with separate repository lists, even when both use the same email address. They are never merged.

## Connect GitHub to a Google sign-in

If you sign in with Google, you can still get the repository and branch dropdowns:

1. Click your name in the top bar to open the account panel.
2. Under **GitHub**, press **Connect GitHub** and approve on GitHub.

The panel then shows "Connected as" with your GitHub username. You still sign in with Google; connecting only tells the site whose public repositories to list. **Disconnect** removes it.

## The account panel

Click your name in the top bar. The panel shows:

- who you are and how you signed in;
- how many repositories you are tracking, out of the limit of 10;
- **Preferences**: dark mode, and whether modules are shown as a tree or a flat list. These are saved in your browser.
- **API access**: your API keys. See [API keys](/docs/api-keys).
- **Sign out**.

## Delete your account

In the account panel, under **Your data**, press **Delete account** and confirm. This removes your account, your repository list, your API keys, and the copies of your repositories held by the site. Nothing on GitHub is touched. Signing in again afterwards starts a new, empty account.

## If you cannot sign in

| Message | Meaning |
|---|---|
| "This account has not been given access to this site." | The site's owner has restricted who may sign in, and your account is not on the list. |
| "GitHub did not confirm a verified primary email address" | Verify your primary email in your GitHub settings and try again. |
| "Sign-in could not be verified." | The sign-in took too long or was started in another browser. Go back and try again. |

## Next steps

- [Repositories and branches](/docs/repositories)
- [API keys](/docs/api-keys)
