# Framehouse Studio

Single-operator video production for a marketing agency. This directory is self-contained. It does not depend on or start the order agent.

## Start on a Mac

1. Use Python 3.10+ and FFmpeg with libx264 on your PATH. Open Terminal in this folder and run `python3 server.py`, or double-click Start.command. The helper opens http://127.0.0.1:8765 in your default browser. Chrome is recommended. Stop the helper with Control-C.
2. For basic offline editing, open Studio.html directly in Chrome. The file and server addresses have **separate browser storage**. Stick to one address and browser profile. Use the server from the outset for MP4 conversion, generated scripts or talking portraits.
3. The first profile is fictional. Click New client and fill out the business details. Write locally generates four editable English scenes. Schedule → Plan 4 weeks adds four draft concepts to the chosen client's calendar. Set a starting date first or use today.
4. Open a draft, edit the four scenes, then update the social post. For local export, add approved photos and a recording of the exact script in Media. A recording overrides the duration. Scene photos replace the portrait in order. Each scene takes a quarter of the video, so pace the narration accordingly. Keep Chrome visible during preview and capture.
5. Choose a format and export. The helper converts to H.264 MP4 with FFmpeg when possible. The original recording is downloadable if conversion fails. Review each download before delivery, especially timing, pronunciation, text wrapping, contrast and claims.
6. Deliveries stores a separate record for each export or imported video. Review in the browser, add approval notes and set Approved. Download the video and social post, send them yourself, then mark Delivered. Use one fee per billable job, leave revisions at zero and log actual payments and costs in USD. The summary spans all clients. Calendar drafts are independent from delivered files. Removing an export also removes its financial record.

## Optional services

Use environment variables only in the Terminal running the helper. On macOS zsh, run the following in this folder. Skip any unused provider. Input is hidden. Never add real secrets to source files or paste them in chat.

```sh
read -rs 'OPENAI_API_KEY?OpenAI key ' && export OPENAI_API_KEY
read -rs 'HEYGEN_API_KEY?HeyGen key ' && export HEYGEN_API_KEY
python3 server.py
```

* Write with AI sends the business fields, direction, language and duration to OpenAI Responses. The default model is gpt-5-mini. Override FRAMEHOUSE_MODEL with a compatible model. Choose 1–12 scripts. The generated batch appears in Schedule. No automatic publishing.
* Talking portrait sends a JPEG or PNG and a complete MP3, WAV or M4A recording to HeyGen after confirmation. Obtain explicit commercial authorization for likeness, voice, AI animation and external processing. Record the release reference, keep signed documents separately and use only consenting private adult presenters. No voice cloning. Provider credits may be charged. Use Check status under Media to retrieve the result. Download and import the MP4 into Deliveries with the corresponding script loaded. The provider video is a separate render and does not include the local canvas design. If a request times out, check provider history before retrying.
* The helper accepts up to 100 MiB per request including encoding. Provider limits may be lower. No calls are made to either provider at startup.

## Data handling

Use a trusted, private browser profile on a protected computer. This local tool has no multi-user authentication or application-level encryption. Do not expose the helper over the network. Browser storage contains client information, job IDs, release references and financial records. IndexedDB stores exports and explicitly saved portrait/recording pairs. Scene photos are session-only. Recheck the recording matches the current script each time you recall it. Forget saved media removes the pair, not exported videos, downloads, metadata or provider copies. Browser cleanup can erase everything. Keep separate protected backups of originals and finished work. Never place client data or keys in the public repository.

## Verification

Run `python3 test.py` for macOS JavaScriptCore tests with a simulated DOM. Run `python3 test_server.py` for provider mocks, origin rejection and real FFmpeg conversions with synthetic silent color frames. Requires FFmpeg with libvpx and libx264, plus ffprobe. Live provider, real browser capture and OS launch checks are separate manual tests.

## Use an authorized voice for new scripts

Start the helper from this directory. For local extraction you need FFmpeg, no API key. For voice cloning, speech and talking portraits, set HEYGEN_API_KEY in the same terminal before starting. The OpenAI key is optional and unrelated to this flow.

1. In Media confirm rights and select a speaking video. Extract audio locally creates a mono WAV from the first audio track of an MP4, MOV or WebM (maximum 100 MiB and 180 seconds). It does not isolate speakers, remove music or remove noise. Listen to the track and use a clean, single-speaker sample of about a minute. Download it before replacing the voiceover if you need a copy.
2. Only proceed with explicit authorization from the private adult speaker for cloning, new words, commercial usage and third-party processing. Add the release reference and a voice name. Confirm consent and choose Create voice from audio. This uploads the WAV or MP3 and voice name to HeyGen. Avoid sending personal details in the name. The reference stays local. Check voice status until ACTIVE. If the request times out check your provider account before retrying.
3. Edit the four Script lines manually, replacing any demo text. Return to Media, confirm permission for the new script, review it and choose Generate narration. The script and saved voice ID are sent to HeyGen. The returned MP3 becomes the current voiceover. Listen and regenerate after any script changes. No separate AI writing request is required.
4. For a photo montage, use Preview and Export. For facial animation, attach the approved portrait, confirm animation rights and request the separate talking video. Check video status for the result. Review pronunciation, accuracy and synchronization before delivery.
5. One linked voice is stored per client in this browser. Unlinking or clearing browser data does not delete the remote clone or any provider assets. On withdrawal of permission stop use, remove provider copies, clear local media and unlink the voice. Recordkeeping and verification of permission remain the operator's responsibility. Provider access and charges depend on your account.

Provider contracts: https://developers.heygen.com/docs/voices/heygen-voice-instant-clone and https://developers.heygen.com/docs/reference/stream-speech

## Description to talking video

Use http://127.0.0.1:8765/#talk after starting the updated server. Pick the correct client and enter the business details. In Media, attach a JPEG or PNG portrait and set up an authorized saved voice as above. Reconfirm the permissions for the script. Choose a duration, describe the video, then click Draft from description. The optional OpenAI writer uses the description as a brief. The English template uses its sentences as spoken content. Edit the words and check the length estimate.

Generate speech & talking video requests fresh narration, adjusts its tempo within limits and sends the new audio with the portrait for animation. A large mismatch stops the video step and asks you to change the script or duration. Speech requests may still cost credits. The app polls for about ten minutes, then offers a manual status check. Use the rendered player or provider link, not Slideshow preview. The latter plays the attached track with still photos. If video submission fails after narration succeeds, listen to the new track and use Animate attached track to avoid paying for speech again. Cloud outputs may vary slightly in duration.

## Existing HeyGen avatar

With HEYGEN_API_KEY set, open http://127.0.0.1:8765/#heygen or use Media uploads → Use my HeyGen avatar. This reads private looks from the key's workspace. Select the client first, confirm rights, enter a local permission reference, then select a completed look under Presenter. Use the default voice or supply an authorized HeyGen voice ID. No portrait upload or separate voice training is needed. Enter the script directly or draft from a description. Confirm authorization and generate. This path sends the look ID, script, optional voice ID and format directly to HeyGen. The time target guides drafting only. Generation uses provider credits after confirmation. Check status retrieves the result. Client changes clear the selection.

## Verify HeyGen without Terminal secrets

Start the helper and open http://127.0.0.1:8765/ on your own Mac. In Connect HeyGen, leave the masked field blank to verify the current key, or paste a full replacement key. Verify & load avatars checks GET /v3/users/me before requesting private avatar looks. The replacement is held in server memory only after successful verification. Restarting resets the override. All tabs using this helper share its workspace. A 401 indicates authentication or workspace access trouble. A 402 means check billing or plan access. Verification does not submit a video.
