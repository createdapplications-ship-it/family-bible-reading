# Family Bible app

Menus: Personal Study, Family Bible Reading, Family Worship, My Account, and Users (admin only).

## Put it online for free

1. **Neon:** create a new project. Copy the connection string. Use a separate project from your other apps.
2. **GitHub:** create a private repository. Upload all files in this folder, including `.streamlit/config.toml`.
3. **Streamlit Community Cloud:** create an app from the repository. The main file is `app.py`.
4. In the app's Settings > Secrets, paste these lines with your own values:

   ```
   database_url = "your Neon connection string"
   setup_code = "a long code that you make up"
   ```

5. In the app's sharing settings, let anyone with the link open it. The family then only needs the app's own login.
6. Open the app. Enter the setup code and create your admin account.
7. Go to **Users > Add user** and add everyone. Each person changes the temporary password at the first sign in.

Never put the real connection string or setup code in GitHub.

## Try it on a computer first

```
pip install -r requirements.txt
streamlit run app.py
```

Without `database_url`, the app saves to a test file named `family.db`. Do not use it this way online, because the data can be erased.

## Who can do what

| Action | Admin | Adults | Kids |
|---|---|---|---|
| Own yearly reading and private notes | Yes | Yes | Yes |
| Mark family reading finished, answer questions | Yes | Yes | Yes |
| Assign readers, add questions, schedule Family Worship | Yes | Yes | No |
| See kids' Personal Study finished status | Yes | Yes | No |
| Add and edit users and groups | Yes | No | No |

## Good to know

- The yearly plan has 3 or 4 chapters a day for 365 days, in Bible order. It starts January 1, 2027. Each person can change their own start date. Admin and adults can change the family one.
- Bible links open jw.org in English or Tagalog. Each person chooses the language in My Account.
- Notes are hidden from everyone else in the app. The owner of the Neon account can still see them in the database.
- Refreshing the browser signs the user out.
- Five wrong passwords lock the account for 10 minutes. A password reset unlocks it.
- To change the time zone, edit `TIMEZONE` at the top of `app.py`.
