from flask import Flask, render_template, request, Response, redirect, url_for, session
import csv
import io
import json
from datetime import datetime
import tempfile
import os
import re

import geopandas as gpd  # shapefile পড়ার জন্য

app = Flask(__name__)
app.secret_key = "change_this_to_a_random_secret_key"  # session এর জন্য

# সব পয়েন্ট (inside + outside, manual + csv)
points = []

# shapefile থেকে আসা GeoJSON data (global)
shapefile_geojson = None

# খুব সিম্পল user store (মেমরিতে)
# key = phone, value = dict(phone, email, password)
users = {}


# ---------- Helper: India boundary check ----------
def is_inside_india(lat, lon):
    """India bounding box: latitude 6 to 38, longitude 68 to 98"""
    return 6 <= lat <= 38 and 68 <= lon <= 98


# ---------- Helper: validation functions ----------
def is_valid_phone(phone: str) -> bool:
    # ঠিক ১০ digit, শুধু সংখ্যা
    return bool(re.fullmatch(r"\d{10}", phone))


def is_valid_email(email: str) -> bool:
    # @nhsrcextn.org দিয়ে শেষ হতে হবে
    return email.lower().endswith("@nhsrcextn.org")


def is_valid_password(pw: str) -> bool:
    # ঠিক ১০ character, অন্তত ১টা uppercase, ১টা lowercase, ১টা digit
    if len(pw) != 10:
        return False
    if not re.search(r"[A-Z]", pw):
        return False
    if not re.search(r"[a-z]", pw):
        return False
    if not re.search(r"\d", pw):
        return False
    return True


# ===================== AUTH ROUTES =====================

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        error = None

        if not is_valid_phone(phone):
            error = "Phone must be exactly 10 digits."
        elif not is_valid_email(email):
            error = "Email must end with @nhsrcextn.org."
        elif not is_valid_password(password):
            error = "Password must be 10 characters with uppercase, lowercase and a number."
        elif phone in users:
            error = "This phone number is already registered."

        if error:
            return render_template("signup.html", error=error, phone=phone, email=email)
        else:
            users[phone] = {
                "phone": phone,
                "email": email,
                "password": password  # demo purpose: plain text
            }
            # সাইন আপ সফল হলে login এ পাঠাই
            return redirect(url_for("login"))

    return render_template("signup.html", error=None, phone="", email="")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")

        user = users.get(phone)
        if not user or user["password"] != password:
            error = "Invalid phone or password."
            return render_template("login.html", error=error, phone=phone)

        # login success
        session["user_phone"] = phone
        return redirect(url_for("index"))

    return render_template("login.html", error=None, phone="")


@app.route("/logout")
def logout():
    session.pop("user_phone", None)
    return redirect(url_for("login"))


# ===================== MAIN DASHBOARD =====================

@app.route("/", methods=["GET", "POST"])
def index():
    global shapefile_geojson

    # auth check
    if "user_phone" not in session:
        return redirect(url_for("login"))

    message = ""
    last_lat = ""
    last_lon = ""

    if request.method == "POST":
        form_type = request.form.get("form_type")

        # ------------------ MANUAL INPUT ------------------
        if form_type == "single":
            lat_str = request.form.get("lat", "").strip()
            lon_str = request.form.get("lon", "").strip()
            last_lat, last_lon = lat_str, lon_str

            if not lat_str or not lon_str:
                message = "Please enter both latitude and longitude."
            else:
                try:
                    lat = float(lat_str)
                    lon = float(lon_str)

                    inside = is_inside_india(lat, lon)

                    points.append({
                        "lat": lat,
                        "lon": lon,
                        "source": "input",
                        "inside": inside,
                        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    })

                    message = "Inside India" if inside else "Outside India (saved)"

                except Exception:
                    message = "Latitude/Longitude must be numeric"

        # ------------------ CSV UPLOAD ------------------
        elif form_type == "csv":
            file = request.files.get("csv_file")
            if not file or file.filename == "":
                message = "Please select a CSV file."
            else:
                try:
                    decoded = file.read().decode("utf-8")
                    rdr = csv.reader(io.StringIO(decoded))

                    total = 0
                    added = 0
                    outside_count = 0

                    for row in rdr:
                        if len(row) < 2:
                            continue
                        try:
                            lat = float(row[0])
                            lon = float(row[1])
                        except Exception:
                            continue

                        total += 1
                        inside = is_inside_india(lat, lon)

                        points.append({
                            "lat": lat,
                            "lon": lon,
                            "source": "csv",
                            "inside": inside,
                            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        })
                        added += 1
                        if not inside:
                            outside_count += 1

                    message = f"CSV rows: {total}, added: {added}, outside India: {outside_count}"

                except Exception as e:
                    print("CSV Error:", e)
                    message = "CSV file read error."

        # ------------------ SHAPEFILE UPLOAD (ZIP) ------------------
        elif form_type == "shapefile":
            file = request.files.get("shapefile")
            if not file or file.filename == "":
                message = "Please select a shapefile ZIP."
            else:
                tmp_path = None
                try:
                    # shapefile ZIP টেম্প ফাইলে সেভ করি
                    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
                    tmp_path = tmp.name
                    file.save(tmp_path)
                    tmp.close()

                    # GeoPandas দিয়ে shapefile পড়ি
                    gdf = gpd.read_file(tmp_path)

                    # GeoJSON এ convert
                    shapefile_geojson = json.loads(gdf.to_json())
                    message = f"Shapefile loaded successfully. Features: {len(gdf)}"

                except Exception as e:
                    print("Shapefile Error:", e)
                    shapefile_geojson = None
                    message = "Error reading shapefile. Make sure it's a valid ZIP."
                finally:
                    if tmp_path and os.path.exists(tmp_path):
                        os.remove(tmp_path)

    # outside India points
    outside_points = [p for p in points if not p["inside"]]
    points_json = json.dumps(points)
    shapefile_json = json.dumps(shapefile_geojson) if shapefile_geojson is not None else "null"

    # 🔹 এখানে phone number mask করলাম
    phone = session.get("user_phone")
    if phone and len(phone) >= 5:
        masked_phone = phone[:5] + "XXXXX"
    else:
        masked_phone = "XXXXX"

    return render_template(
        "index.html",
        message=message,
        last_lat=last_lat,
        last_lon=last_lon,
        points=points,
        outside_points=outside_points,
        points_json=points_json,
        shapefile_json=shapefile_json,
        user_phone=phone,          # original number চাইলে use করতে পারো
        masked_phone=masked_phone  # UI তে দেখাবো
    )


# 👉 সব পয়েন্টের (inside + outside) CSV
@app.route("/download_all_csv")
def download_all_csv():
    if "user_phone" not in session:
        return redirect(url_for("login"))

    out = io.StringIO()
    wr = csv.writer(out)
    wr.writerow(["Index", "Latitude", "Longitude", "InsideIndia", "Created", "Source"])

    for i, p in enumerate(points, start=1):
        wr.writerow([
            i,
            p["lat"],
            p["lon"],
            "Yes" if p["inside"] else "No",
            p["created_at"],
            p["source"]
        ])

    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=all_points_india.csv"}
    )


# 👉 শুধু OUTSIDE India পয়েন্টের CSV
@app.route("/download_wrong_csv")
def download_wrong_csv():
    if "user_phone" not in session:
        return redirect(url_for("login"))

    outside = [p for p in points if not p["inside"]]

    out = io.StringIO()
    wr = csv.writer(out)
    wr.writerow(["Index", "Latitude", "Longitude", "Created", "Source"])

    for i, p in enumerate(outside, start=1):
        wr.writerow([i, p["lat"], p["lon"], p["created_at"], p["source"]])

    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=outside_india_points.csv"}
    )


if __name__ == "__main__":
    app.run(debug=True)
