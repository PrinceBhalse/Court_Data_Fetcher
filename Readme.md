# **District Court Case Scraper (HP-Chamba)**

This application is designed to fetch and display the current status and details of cases filed in the District Courts of Chamba, Himachal Pradesh, by scraping the public e-Courts portal.

## **🚀 Overview**

The application is structured as a single-file solution (app.py is assumed to contain both the web server logic and the data scraping routines), providing a simple, user-friendly interface to query case records by **Case Type**, **Case Number**, and **Case Year**.

### **Core Features**

* **Case Search:** Input specific criteria to pull active case data.  
* **Real-time Results:** Displays key case information, including parties, last/next hearing dates, and current status.  
* **Error Handling:** Includes specific detection for critical scraping failures.

## **🛠️ Usage**

1. **Input Criteria:** Enter the required details (Case Type, Case Number, and Year) in the form.  
2. **Search:** Click the **Search Case Status** button.  
3. **View Results:** The application will display the fetched case data or an appropriate error message if the case is not found or the connection fails.

## **⚠️ Known Limitations and Stability Issues**

The functionality of this application is highly dependent on the stability and security measures of the target external website (the e-Courts portal). Due to the nature of web scraping, the application is inherently fragile.

### **1\. High Vulnerability to Anti-Bot Measures**

The scraping backend is prone to failure whenever the target website updates its security or anti-bot mechanisms.

* **CAPTCHA Errors:** The most common failure mode involves the backend being blocked due to an inability to bypass or solve CAPTCHAs, leading to an immediate HTTP 500 error.  
* **IP Blocks:** Excessive or rapid requests can lead to the server IP being temporarily or permanently blocked, rendering the scraper useless until the block is lifted.

### **2\. Critical Cookie Management Failures**

As recently reported, the application is susceptible to low-level scraping errors related to session management.

* **Multiple Cookie Error:** Failures like "Scraping Error during CAPTCHA fetch. Details: There are multiple cookies with name..." indicate a severe session state issue where the scraping logic cannot correctly identify or use session cookies. This requires immediate intervention and code maintenance in the Python backend.

### **3\. External Website Structure Changes**

Any non-cosmetic update to the e-Courts portal's HTML structure (e.g., changing element IDs, names, or the flow of data submission) will immediately **break the scraping logic**, necessitating code changes to adapt to the new structure.

### **4\. Limited Scalability (Single-File Architecture)**

While convenient for deployment, packaging the frontend (HTML/JS) and backend (Python scraping) into a single file (app.py assumed) creates challenges for maintenance, debugging, and scaling the scraping operation.