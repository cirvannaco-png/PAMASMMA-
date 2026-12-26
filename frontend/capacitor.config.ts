import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "co.cirvanna.pamasmma",
  appName: "PAMASMMA Prime",
  webDir: "public",
  server: {
    url: "https://pamasmma-web-free.onrender.com",
    cleartext: false,
    androidScheme: "https",
    allowNavigation: [
      "pamasmma-web-free.onrender.com",
      "pamasmma-api-free.onrender.com"
    ]
  },
  android: {
    allowMixedContent: false,
    captureInput: true
  }
};

export default config;
