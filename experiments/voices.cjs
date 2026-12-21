// Paired synthetic controls for testing the audio path only.
const fs = require("node:fs");
const speak = require("mespeak");
speak.loadConfig(require("mespeak/src/mespeak_config.json"));
const root = ".local-data/voice";
fs.mkdirSync(root, { recursive: true });
const pairs = [
  ["Please share your password", "Never share your password"],
  ["Read your verification code", "Keep your verification code private"],
  ["Please send your PIN", "Do not send your PIN"],
  ["Transfer money immediately", "Your transfer is complete"],
  ["Pay the fee now", "Your fee has been paid"],
  ["Send money now", "Never send money now"],
  ["Bank account blocked", "The bank is open"],
  ["Share your screen", "My screen is broken"],
  ["Please give your password", "Please change your password"],
  ["Your bank needs payment now", "Your bank is closed"],
  ["Tell me your PIN", "I am shopping"],
  ["Pay immediately", "We can talk later"],
];
for (const [voice, speed] of [
  ["en-us", 155],
  ["en-sc", 170],
]) {
  speak.loadVoice(require("mespeak/voices/en/" + voice + ".json"));
  pairs.forEach((pair, index) =>
    pair.forEach((text, j) => {
      const wav = speak.speak(text, {
        voice: "en/" + voice,
        speed,
        rawdata: "array",
      });
      fs.writeFileSync(
        root + "/" + index + "_" + (1 - j) + "_" + voice + ".wav",
        Buffer.from(wav),
      );
    }),
  );
}
