const express = require("express");
const mongoose = require("mongoose");
const admin = require("firebase-admin");

const app = express();
app.use(express.json());

/* =======================
   🔥 FIREBASE CONNECTION
======================= */

// Load your Firebase service key JSON
const serviceAccount = require("./remote-classroom-b20d5-firebase-adminsdk-fbsvc-895e72474d.json");

admin.initializeApp({
  credential: admin.credential.cert(serviceAccount),
});

// Firestore DB
const db = admin.firestore();

console.log("Firebase Connected 🚀");


/* =======================
   🔥 MONGODB CONNECTION
======================= */

mongoose.connect("mongodb://localhost:27017", {
  useNewUrlParser: true,
  useUnifiedTopology: true,
})
.then(() => console.log("MongoDB Connected 🚀"))
.catch((err) => console.log(err));


/* =======================
   🔥 MONGO SCHEMA
======================= */

const User = mongoose.model("User", {
  name: String,
  email: String,
});


/* =======================
   🔥 API
======================= */

app.post("/user", async (req, res) => {
  try {
    const { name, email } = req.body;

    // Save to MongoDB
    const user = await User.create({ name, email });

    // Save to Firebase
    await db.collection("users").add({ name, email });

    res.json({
      message: "Saved in both MongoDB & Firebase 🚀",
      user,
    });

  } catch (error) {
    res.status(500).json({ error: error.message });
  }
});


/* =======================
   🔥 SERVER
======================= */

app.listen(5000, () => console.log("Server running 🚀"));