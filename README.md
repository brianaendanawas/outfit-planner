# Outfit Planner (Week 4 — Serverless CRUD)

Simple serverless app to track items (tops/bottoms/shoes) and assemble outfits.

## Stack
- API: API Gateway + Lambda (Node/Python), DynamoDB (single-table)
- Client: Static HTML/JS (S3 website)
- Delivery: CloudFront (HTTPS), OAC
- CORS: Lambda adds `Access-Control-Allow-*` headers

## Endpoints
- GET /items
- POST /items
- GET /outfits
- POST /outfits

## Quick Start
1. Open the site (HTTPS via CloudFront).
2. Set **API Base** to your Invoke URL.
3. Paste **API Key** if required.
4. Use buttons to create/list items and outfits.

## Notes
- Validation: Outfit creation checks item IDs.
- Client stores API Base & API Key in localStorage.
- To update client:  
  `aws cloudfront create-invalidation --distribution-id DIST_ID --paths "/index.html"`

## Screenshots
![Home page](images/screenshot-home.png)
![Items + outfit](images/items-outfits.png)
