export default (client) => ({
  fetchSignIn() {
    return client.get('/arabase/labib/')
  },
  enter({ pass, query, switchAccount }) {
    return client.post('/arabase/labib/', {
      labib_pass: pass,
      query,
      switch: switchAccount,
    })
  },
})
